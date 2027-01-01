"""The model gets the machine: capabilities from facts, not from wording.

Nothing here may add or remove a tool because of how a request is phrased, and
no distribution may be assumed. Installing is an ordinary reviewed command.
"""
import json
from pathlib import Path
import threading
import unittest
from unittest.mock import Mock,patch

import actions
import engine
import permissions
import planning
import providers
import toolkit
import toolkit

REQUEST = 'install light video player on my pc'
INSTALLERS = ('apt-get install -y mpv','dnf install -y mpv','pacman -S --noconfirm mpv',
              'zypper install -y mpv','apk add mpv','sudo dnf install -y mpv',
              'sudo pacman -S --noconfirm mpv','brew install mpv')


def native(*tasks):
    return toolkit.decode(dict(content=None,tool_calls=[
        dict(id=str(i),type='function',function=dict(name=t['action'],
            arguments={k:v for k,v in t.items() if k!='action'})) for i,t in enumerate(tasks)]))


class Planning(unittest.TestCase):
    def setUp(self):
        self.stop = threading.Event()
        self.approve = Mock(return_value=True)
        self.show = Mock()
        self.receipts = []

    def launch(self,request,replies,**kwargs):
        self.model = Mock(side_effect=replies)
        return engine.run(self.model,[dict(role='user',content=request)],Path.cwd(),self.approve,
                          self.show,self.stop,receipts=self.receipts,**kwargs)

    def test_no_installer_tool_exists(self):
        """There is no per-distribution tool to be wrong about."""
        for name in ('propose_install','install','package_search','package_status',
                     'installed','latest'):
            self.assertNotIn(name,toolkit.SPECS)
            self.assertNotIn(name,engine.available(request=REQUEST))
        self.assertIn('shell',engine.available())

    def test_a_request_never_changes_the_capabilities(self):
        every = set(engine.available())
        for request in ('hello','How do I install a video player?','Explain how to install VLC',
                        'Should I install a text editor?','Recommend a calculator',
                        'Find a good app without installing anything','Do not install anything',
                        'Install a player on my Windows PC','install a viewer on another machine',
                        'Install a game on my phone','Install a player if it is free',
                        'install https://example.org/player','install ./package.deb',
                        'Here is a transcript: install a music player',REQUEST):
            with self.subTest(request=request):
                self.assertEqual(set(engine.available(request=request)),every)

    def test_install_intent_is_guidance_only(self):
        for request in (REQUEST,'Install a browser','Please install a lightweight text editor',
                        'Get a drawing application installed','install a remote desktop client'):
            with self.subTest(request=request):
                self.assertEqual(engine.intent(request),'install')
                hint = planning.hint(request)
                self.assertIn('system_info',hint)
                self.assertNotIn('propose_install',hint)
        for request in ('How do I install a video player?','Explain how to install VLC',
                        'Should I install a text editor?'):
            self.assertTrue(engine.advice(request),request)
            self.assertIn('advice',planning.hint(request))
        self.assertEqual(planning.hint('hello'),'')

    def test_every_installer_reaches_the_model(self):
        """A Fedora or Arch command is no more forbidden than an APT one."""
        for command in INSTALLERS:
            with self.subTest(command=command):
                self.approve.reset_mock()
                with patch.object(engine,'shell',return_value='Exit 0\ninstalled') as run:
                    answer = self.launch(REQUEST,[native(dict(action='shell',command=command,write='true')),
                                                  'Done.'])
                self.assertEqual(answer,'Done.')
                run.assert_called_once()
                self.assertEqual(self.approve.call_args.args[0]['command'],command)
                self.assertEqual(self.approve.call_args.args[0]['action'],'shell')

    def test_root_is_requested_with_sudo(self):
        self.assertEqual(engine.elevated('sudo dnf install -y mpv'),'dnf install -y mpv')
        self.assertEqual(engine.elevated('  sudo   id  '),'id')
        self.assertEqual(engine.elevated('dnf install mpv'),'')
        self.assertEqual(engine.elevated('echo sudo'),'')

    def test_an_elevated_command_uses_the_desktop_prompt(self):
        with patch.object(engine,'elevate_prompt',return_value='/usr/bin/pkexec'):
            args,confined,budget,asked,locked = engine.shell_command(
                'sudo dnf install -y mpv',Path.cwd(),write=True)
            plain = engine.shell_command('ls',Path.cwd(),write=False)
        self.assertEqual(args,['/usr/bin/pkexec','--disable-internal-agent','/bin/sh','-c',
                               'dnf install -y mpv'])
        self.assertFalse(confined)
        self.assertTrue(asked)
        self.assertGreater(budget,60)
        self.assertFalse(plain[3])
        self.assertEqual(plain[2],30)

    def test_a_command_without_the_write_flag_may_change_files(self):
        task = toolkit.validate(dict(action='shell',command='abc-tool --list'))
        self.assertTrue(permissions.changes(task))
        read = toolkit.validate(dict(action='shell',command='abc-tool --list',write='false'))
        self.assertFalse(permissions.changes(read))
        for bad in (dict(action='shell',write='false'),
                    dict(action='shell',command='ls',mode='silent')):
            with self.subTest(bad=bad), self.assertRaises(toolkit.ToolError):
                toolkit.validate(bad)

    def test_a_command_that_raises_polkit_itself_is_not_sandboxed(self):
        with patch.object(engine.sandbox,'wrap') as wrap:
            for command in ('pkexec dnf install -y mpv','sudo pacman -S mpv','doas apk add mpv'):
                engine.shell_command(command,Path.cwd(),write=True)
            wrap.assert_not_called()

    def test_commands_are_confined_when_they_do_not_need_root(self):
        with patch.object(engine.sandbox,'wrap',return_value=['/usr/bin/bwrap','x']) as wrap:
            args,confined,budget,asked,locked = engine.shell_command('ls -l',Path.cwd(),write=True)
        wrap.assert_called_once()
        self.assertEqual(args,['/usr/bin/bwrap','x'])
        self.assertTrue(confined)

    def test_a_claim_is_not_an_install(self):
        """Prose cannot install anything: the model has to run the command."""
        with patch.object(engine,'shell',return_value='Exit 0\ninstalled') as run:
            answer = self.launch(REQUEST,['I installed mpv for you.',
                                          native(dict(action='shell',command='dnf install -y mpv',
                                                      write='true')),
                                          'Done.'])
        self.assertEqual(answer,'Done.')
        self.assertEqual(self.model.call_count,3)
        run.assert_called_once()

    def test_a_question_may_look_at_this_machine(self):
        """Asking what is here is answered by looking, not by refusing to look."""
        for request in ('what is installed on this computer','what is my kernel version',
                        'do not install anything, is ffmpeg already here?'):
            with self.subTest(request=request):
                self.assertTrue(engine.advice(request))
                with patch.object(engine,'shell',return_value='Exit 0\nzzz') as run:
                    answer = self.launch(request,[native(dict(action='shell',
                                                              command='pacman -Q',
                                                              write='false')),'Answered.'])
                self.assertEqual(answer,'Answered.')
                run.assert_called_once()
                # And it is silent in Balanced: nothing can be written, nothing changes.
                policy = permissions.Policy('balanced',Path.cwd(),dict(shell=True),advice=True)
                with patch.multiple(permissions.sandbox,enabled=Mock(return_value=True),
                                    readonly=Mock(return_value=True)):
                    self.assertEqual(policy.reason(dict(action='shell',command='pacman -Q',
                                                        write='false'),False,Path.cwd()),'')

    def test_advice_asks_before_a_change_instead_of_refusing(self):
        policy = permissions.Policy('autonomous',Path.cwd(),dict(shell=True),advice=True)
        with patch.multiple(permissions.sandbox,enabled=Mock(return_value=True),
                            readonly=Mock(return_value=True)):
            self.assertIn('advice',policy.reason(dict(action='shell',command='touch a',
                                                      write='true'),False,Path.cwd()))
        task = dict(action='shell',command='sudo apt install -y vlc',write='true')
        self.assertIn('administrator',policy.reason(task,False,Path.cwd()))
        with patch.object(engine,'shell',return_value='Exit 0\n') as run:
            self.launch('How do I install VLC?',[native(task),'Use your software centre.'])
        # The proposal reaches the user's decision instead of being thrown away.
        self.assertIn(task,[call.args[0] for call in self.approve.call_args_list])
        run.assert_called_once()

    def test_decisions_and_device_context(self):
        for request in ('Who are you?', 'Explain photosynthesis','Write an email',
                        'How can I install software on my Windows laptop?',
                        'Recommend a good film','How to install https://example.org/'):
            self.assertFalse(planning.needs_system(request,engine.intent(request)),request)
        for request in (REQUEST,'Which app should I use?', 'Suggest an editor for my computer',
                        'How do I install software?', 'What is running on this machine?'):
            self.assertTrue(planning.needs_system(request,engine.intent(request)),request)
        self.assertIn('create',engine.available(request='Compare these and save a report'))
        self.assertIn('create',engine.available(request='Which app should I use?'))

    def test_approval_modes(self):
        for mode in permissions.MODES:
            policy = permissions.Policy(mode,Path.cwd(),{'shell':True})
            self.assertFalse(policy.automatic(dict(action='shell',
                                                   command='sudo dnf install -y mpv'),False,Path.cwd()))
            self.assertEqual(policy.automatic(dict(action='shell',command='pwd'),False,Path.cwd()),
                             mode=='autonomous')

    def test_native_and_text_schema(self):
        names = engine.available()
        for provider in ('gemini','claude','openai','local'):
            session = providers.Session(providers.Catalogue({}).providers[provider],'test','',names)
            self.assertIn("'name': 'shell'",str(session.tools))
            self.assertNotIn('propose_install',str(session.tools))
        protocol = toolkit.text_protocol(names)
        self.assertIn('"action": "shell"',protocol)
        self.assertIn('administrator',protocol)
        self.assertNotIn('propose_install',protocol)


if __name__=='__main__':
    unittest.main()

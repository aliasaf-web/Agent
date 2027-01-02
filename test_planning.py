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

    def test_prompt_is_independent_of_request_wording(self):
        prompts = []
        for text in (REQUEST, 'How can I do that?', '¿Puedes explicarlo?', 'Hello'):
            self.assertEqual(self.launch(text,['Which version?']),'Which version?')
            prompts.append(self.model.call_args.args[0][0]['content'])
        self.assertEqual(len(set(prompts)),1)
        self.approve.assert_not_called()

    def test_every_installer_reaches_the_model(self):
        """A Fedora or Arch command is no more forbidden than an APT one."""
        for command in INSTALLERS:
            with self.subTest(command=command):
                self.approve.reset_mock()
                with patch.object(engine,'shell',return_value='Exit 0\ninstalled') as run:
                    answer = self.launch(REQUEST,[native(dict(action='shell',command=command,write='true')),
                                                  'Done.'])
                self.assertIn('unverified',answer)
                self.assertTrue(answer.endswith('Done.'))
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
            args,confined,asked,locked = engine.shell_command(
                'sudo dnf install -y mpv',Path.cwd(),write=True)
            plain = engine.shell_command('ls',Path.cwd(),write=False)
        self.assertEqual(args,['/usr/bin/pkexec','--disable-internal-agent','dnf','install','-y','mpv'])
        self.assertFalse(confined)
        self.assertTrue(asked)
        self.assertFalse(plain[2])
        self.assertEqual(plain[3],plain[1] and engine.sandbox.readonly())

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
            args,confined,asked,locked = engine.shell_command('ls -l',Path.cwd(),write=True)
        wrap.assert_called_once()
        self.assertEqual(args,['/usr/bin/bwrap','x'])
        self.assertTrue(confined)

    def test_a_probe_is_not_an_install(self):
        with patch.object(engine,'shell',return_value='Exit 0\\nLinux') as run:
            answer = self.launch(REQUEST,[native(dict(action='shell',command='uname',write='false')),
                                          'I installed it for you.'])
        self.assertIn('No change was verified',answer)
        run.assert_called_once()

    def test_a_question_may_look_at_this_machine(self):
        """Asking what is here is answered by looking, not by refusing to look."""
        for request in ('what is installed on this computer','what is my kernel version',
                        'do not install anything, is ffmpeg already here?'):
            with self.subTest(request=request):
                self.assertIn('shell',engine.available(request=request))
                with patch.object(engine,'shell',return_value='Exit 0\nzzz') as run:
                    answer = self.launch(request,[native(dict(action='shell',
                                                              command='pacman -Q',
                                                              write='false')),'Answered.'])
                self.assertTrue(answer.endswith('Answered.'))
                run.assert_called_once()
                # And it is silent in Balanced: nothing can be written, nothing changes.
                policy = permissions.Policy('balanced',Path.cwd(),dict(shell=True,confirm_changes=True))
                with patch.multiple(permissions.sandbox,enabled=Mock(return_value=True),
                                    readonly=Mock(return_value=True)):
                    self.assertEqual(policy.reason(dict(action='shell',command='pacman -Q',
                                                        write='false'),False,Path.cwd()),'')

    def test_advice_asks_before_a_change_instead_of_refusing(self):
        policy = permissions.Policy('autonomous',Path.cwd(),dict(shell=True,confirm_changes=True))
        with patch.multiple(permissions.sandbox,enabled=Mock(return_value=True),
                            readonly=Mock(return_value=True)):
            self.assertIn('Review',policy.reason(dict(action='shell',command='touch a',
                                                      write='true'),False,Path.cwd()))
        task = dict(action='shell',command='sudo apt install -y vlc',write='true')
        self.assertIn('administrator',policy.reason(task,False,Path.cwd()))
        with patch.object(engine,'shell',return_value='Exit 0\n') as run:
            self.launch('How do I install VLC?',[native(task),'Use your software centre.'])
        # The proposal reaches the user's decision instead of being thrown away.
        self.assertEqual(task['command'],self.approve.call_args.args[0]['command'])
        run.assert_called_once()

    def test_context_is_requested_by_model(self):
        with patch.object(engine,'perform',return_value='Device facts') as op:
            self.assertEqual(self.launch('Check this machine',[native(dict(action='system_info')),'OK']),'OK')
            op.assert_called_once()
            self.assertIn('Device facts',str(self.model.call_args.args[0]))

    def test_approval_modes(self):
        for mode in permissions.MODES:
            policy = permissions.Policy(mode,Path.cwd(),{'shell':True})
            self.assertFalse(policy.automatic(dict(action='shell',
                                                   command='sudo dnf install -y mpv'),False,Path.cwd()))
            self.assertEqual(policy.automatic(dict(action='shell',command='pwd'),False,Path.cwd()),
                             mode=='autonomous' and engine.sandbox.enabled())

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

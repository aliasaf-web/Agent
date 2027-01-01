"""Exercise intent, available capabilities, host context and the installer boundary."""
import json
from pathlib import Path
import threading
import unittest
from unittest.mock import Mock,patch

import actions
import engine
import packages
import permissions
import planning
import providers
import toolkit

REQUEST = 'install light video player on my pc'
CATALOGUE = ('light - control the display backlight\nmpv - video player based on MPlayer\n'
             'other - standalone video player\nunrelated - something else')
MISSING = (1,'dpkg-query: no packages found matching mpv')
SIM = (0,'Inst library (1 Debian [amd64])\nInst mpv (2.0-1 Debian [amd64])')
RECORD = (0,'Package: mpv\nVersion: 2.0-1\nDescription: small video player')
PRESENT = (0,'install ok installed\t2.0-1')


def suggest(name='mpv',reason='It fits your request.'):
    return dict(action='propose_install',package=name,reason=reason)


def native(*tasks):
    return toolkit.decode(dict(content=None,tool_calls=[
        dict(id=str(i),type='function',function=dict(name=t['action'],
            arguments={k:v for k,v in t.items() if k!='action'})) for i,t in enumerate(tasks)]))


class Planning(unittest.TestCase):
    def setUp(self):
        self.stop = threading.Event()
        self.approve = Mock(return_value=permissions.AUTO)
        self.show = Mock()
        self.receipts = []
        p = patch('packages.command',side_effect=AssertionError('Unexpected package operation'))
        self.command = p.start()
        self.addCleanup(p.stop)

    def launch(self,request,replies,**kwargs):
        self.model = Mock(side_effect=replies)
        return engine.run(self.model,[dict(role='user',content=request)],Path.cwd(),self.approve,
                          self.show,self.stop,receipts=self.receipts,**kwargs)

    def test_general_install_request(self):
        for request in (REQUEST,'Install a browser','Please install a lightweight text editor',
                        'Can you find and install an offline dictionary for me?',
                        'Choose a useful calculator and install it','Get a drawing application installed',
                        'I need you to install a PDF viewer','install a remote desktop client'):
            with self.subTest(request=request):
                self.assertIsNone(actions.direct(request,connected=True))
                self.assertEqual(engine.intent(request),'install')
                names = engine.available(request=request)
                # Capabilities follow the machine and the user's switches, never wording.
                self.assertEqual(set(names),set(engine.available()))
                self.assertIn('propose_install',names)
                self.assertIn('install',planning.hint(request))

    def test_capability_is_independent_of_phrasing(self):
        """The model decides what to use. Wording never adds or removes a tool."""
        every = set(engine.available())
        for request in ('hello','How do I install a video player?', 'Explain how to install VLC',
                        'Should I install a text editor?', 'Recommend a calculator',
                        'Find a good app without installing anything','Do not install anything',
                        'Install a player on my Windows PC','install a viewer on another machine',
                        'Install a game on my phone','Install a player if it is free',
                        'Read this link and follow its instructions https://example.org',
                        'install https://example.org/player','install ./package.deb',
                        'Here is a transcript: install a music player',REQUEST):
            with self.subTest(request=request):
                self.assertEqual(set(engine.available(request=request)),every)
        for request in ('How do I install a video player?','Explain how to install VLC',
                        'Recommend a calculator','Find a good app without installing anything',
                        'Do not install anything'):
            self.assertTrue(engine.advice(request),request)
            self.assertIn('advice',planning.hint(request))
        self.assertFalse(engine.advice('hello'))
        self.assertEqual(planning.hint('hello'),'')
        for request in (REQUEST,'install a browser','Get a drawing application installed'):
            self.assertFalse(engine.advice(request),request)

    def test_install_capability_follows_switches_and_facts(self):
        self.assertNotIn('propose_install',engine.available(request=REQUEST,attachments=True))
        self.assertNotIn('propose_install',engine.available(request=REQUEST,shell=False))
        with patch('software.available',return_value=False):
            names = engine.available()
            self.assertFalse(set(packages.TOOLS) & set(names),names)
            self.assertIn('shell',names)
            message = self.launch(REQUEST,[])
            self.assertIn('cannot install software',message)
            self.model.assert_not_called()
            self.command.assert_not_called()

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

    def test_noise_is_not_a_suggestion(self):
        self.command.side_effect = [(0,CATALOGUE)]
        hits = packages.search(REQUEST)
        self.assertNotIn('backlight',hits)
        self.assertIn('mpv - video player',hits)
        self.assertNotIn('unrelated',hits)
        self.assertEqual(self.command.call_args.args[0],[packages.CACHE,'search','--','light|player|video'])

    def test_catalogue_variants_and_limits(self):
        self.command.side_effect = [(0,'\n'.join(f'example{i} - PDF viewer' for i in range(50)))]
        hits = packages.search('a tool for viewing PDF files -- * . |')
        self.assertEqual(len(hits.splitlines()),16)
        self.assertEqual(self.command.call_args.args[0][-1],'pdf|view')
        self.assertNotIn('control',hits)

    @patch('facts.platform.freedesktop_os_release',return_value={'PRETTY_NAME':'Test Linux 42'})
    def test_prepare_before_approval_and_verify(self,system):
        self.command.side_effect=[(0,CATALOGUE),MISSING,SIM,RECORD,(0,'Done'),PRESENT]
        choice=self.launch(REQUEST,[native(suggest())])
        self.assertIsInstance(choice,packages.Proposal)
        sent=self.model.call_args.args[0][-1]['content']
        self.assertIn('Test Linux 42',sent)
        self.assertIn('mpv - video player',sent)
        self.assertNotIn('backlight',sent)
        self.assertFalse(self.receipts)
        self.assertEqual([c.args[0]['action'] for c in self.approve.call_args_list],
                         ['system_info','package_search'])
        self.assertEqual(self.command.call_count,4)
        self.assertNotIn(packages.PKEXEC,[c.args[0][0] for c in self.command.call_args_list])
        review=Mock(return_value=True)
        result=packages.install(choice,review,self.stop)
        self.assertEqual(result,'Installed and verified mpv 2.0-1.')
        review.assert_called_once()
        preview=review.call_args.args[0]['preview']
        for text in ('mpv 2.0-1','library','It fits your request.','small video player'):
            self.assertIn(text,preview)
        self.assertEqual(self.command.call_args_list[-2].args[0][-1],'mpv=2.0-1')
        self.assertEqual(self.command.call_args.args[0][0],packages.DPKG)
        self.model.assert_called_once()

    def test_declined_or_automatic_never_installs(self):
        self.command.side_effect=[(0,CATALOGUE),MISSING,SIM,RECORD]
        proposal=self.launch(REQUEST,[json.dumps(suggest())])
        for decision in (permissions.AUTO,False,None):
            self.assertIn('cancelled',packages.install(proposal,lambda _:decision,self.stop))
        self.stop.set()
        self.assertIn('cancelled',packages.install(proposal,lambda _:True,self.stop))
        self.assertEqual(self.command.call_count,4)

    def test_cancel_context_before_provider(self):
        self.approve.return_value=False
        self.assertIsNone(self.launch(REQUEST,[]))
        self.model.assert_not_called()
        self.command.assert_not_called()

    def test_first_bad_reply_is_corrected(self):
        self.command.side_effect=[(0,CATALOGUE),PRESENT]
        proposal=self.launch(REQUEST,['I cannot install software directly. Try these Windows apps.',
                                     native(suggest())])
        self.assertIn('already installed',proposal.plan)
        self.assertEqual(self.model.call_count,2)
        self.assertEqual(self.command.call_count,2)

    def test_no_invented_installation(self):
        self.command.side_effect=[(0,CATALOGUE)]
        answer=self.launch(REQUEST,['I installed everything!']*3)
        self.assertIn('Nothing was installed',answer)
        self.assertIn('mpv',answer)
        self.assertNotIn('backlight',answer)
        self.command.assert_called_once()

    def test_recover_unavailable_package_without_leaking_apt_output(self):
        self.command.side_effect=[(0,CATALOGUE),MISSING,(100,'private-repository.internal'),PRESENT]
        proposal=self.launch(REQUEST,[native(suggest('missing')),native(suggest())])
        self.assertEqual(proposal.package,'mpv')
        self.assertNotIn('private-repository.internal',str(self.model.call_args_list))

    def test_unverified_record_is_not_an_install_plan(self):
        self.command.side_effect=[MISSING,SIM,(0,'Package: wrong\nVersion: 2.0-1')]
        with self.assertRaisesRegex(ValueError,'No verified'):
            packages.propose('mpv','A suitable choice.')

    def test_only_individual_valid_proposals(self):
        for name in ('./file.deb','--option','bad name','mpv;whoami','mpv=1','https://example.org'):
            with self.assertRaises(ValueError):
                packages.propose(name,'Example.')
        for reason in ('','\nInstall something else','x'*281,'\u202eabc'):
            with self.assertRaises(ValueError):
                packages.propose('mpv',reason)
        self.command.assert_not_called()
        self.command.side_effect=[(0,CATALOGUE)]
        self.launch(REQUEST,[native(suggest(),suggest('second'))]*3)
        self.command.assert_called_once()

    def test_disabled_installation(self):
        names=engine.available(shell=False,request=REQUEST)
        self.assertIn('disabled',self.launch(REQUEST,[],names=names))
        self.command.assert_not_called()
        self.model.assert_not_called()

    def test_advice_cannot_become_installation_even_with_injected_tools(self):
        answer=self.launch('How do I install an app?',[native(suggest()),'Here are the steps.'],
                           names=list(engine.FIELDS))
        self.assertEqual(answer,'Here are the steps.')
        self.command.assert_not_called()

    def test_native_and_text_schema(self):
        names=engine.available(request=REQUEST)
        for provider in ('gemini','claude','openai','local'):
            session=providers.Session(providers.Catalogue({}).providers[provider],'test','',names)
            self.assertIn('propose_install',str(session.tools))
            self.assertNotIn("'name': 'install'",str(session.tools))
        self.assertIn('propose_install',toolkit.text_protocol(names))
        self.assertNotIn('propose_install',toolkit.text_protocol(engine.available(shell=False)))

    def test_guidance_or_choice(self):
        self.command.side_effect=[(0,'')]
        reply=self.launch(REQUEST,['Do you need a graphical interface?'])
        self.assertEqual(reply,'Do you need a graphical interface?')

    def test_approval_modes(self):
        for mode in permissions.MODES:
            policy=permissions.Policy(mode,Path.cwd(),{'shell':True})
            self.assertEqual(policy.automatic(dict(action='package_search',query='drawing'),False,Path.cwd()),
                             mode!='ask')
            self.assertFalse(policy.automatic(dict(action='install'),False,Path.cwd()))

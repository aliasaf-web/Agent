import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch

import actions
import engine
import packages
import providers


MISSING = (1,'dpkg-query: no packages found matching chromium')
SIM = (0,'Inst helper (1 Debian [amd64])\nInst chromium (123.4-1~deb13u1 Debian [amd64])\nConf chromium')
PRESENT = (0,'install ok installed\t123.4-1~deb13u1')


class Installation(unittest.TestCase):
    def setUp(self):
        # Match the boundary used by the production adapter. Never invoke pkexec.
        mock = patch('packages.command')
        self.call = mock.start()
        self.addCleanup(mock.stop)
        self.stop = threading.Event()
        self.allow = Mock(return_value=True)

    def install(self):
        return packages.install('chromium',self.allow,self.stop)

    def test_exact_questions(self):
        task = actions.direct('tell me how to install chromium')
        self.assertEqual(task,dict(action='instructions',package='chromium'))
        self.assertIn('sudo apt install chromium',packages.instructions(task['package']))
        for text in ('install chromium browser in my pc','Please install Chromium on my PC',
                     'can you install chromium for me?', '/install chromium'):
            self.assertEqual(actions.direct(text),dict(action='install',package='chromium'))
        self.assertEqual(actions.direct('is chromium installed?')['action'],'installed')
        self.assertEqual(actions.direct('install it','chromium')['package'],'chromium')
        self.assertEqual(actions.direct('install it')['action'],'clarify')
        self.call.assert_not_called()

    def test_invalid_packages(self):
        for name in ('--help','../a','foo.deb','a:b','chromium; echo hello','a b','expr*','foo-','foo+','http://example'):
            with self.subTest(name=name), self.assertRaises(ValueError):
                packages.install(name,self.allow,self.stop)
        self.call.assert_not_called()

    def test_installed(self):
        self.call.return_value = PRESENT
        self.assertIn('already installed',self.install())
        self.allow.assert_not_called()
        self.call.assert_called_once()

    def test_absent_package_does_not_require_a_version(self):
        for status in ('unknown ok not-installed','unknown ok not-installed\t',
                       'deinstall ok config-files','deinstall ok config-files\t1.0'):
            with self.subTest(status=status):
                self.call.return_value = (0,status)
                self.assertEqual(packages.status('mpv',latest=True),'mpv is not installed.')

    def test_invalid_status_does_not_start_installation(self):
        for result in ((2,'unknown ok not-installed'),(0,'install ok installed'),
                       (0,'install ok installed\t'),(0,'unknown reinstreq not-installed'),
                       (0,'warning\nunknown ok not-installed'),(0,'unexpected output')):
            with self.subTest(result=result):
                self.call.reset_mock()
                self.call.return_value = result
                with self.assertRaises(ValueError):
                    self.install()
                self.call.assert_called_once()
                self.allow.assert_not_called()

    def test_real_flow_simulated(self):
        self.call.side_effect = [MISSING,SIM,(0,'ok'),PRESENT]
        self.assertEqual(self.install(),'Installed and verified chromium 123.4-1~deb13u1.')
        self.allow.assert_called_once()
        self.assertIn('helper',self.allow.call_args.args[0]['preview'])
        commands = [c.args[0] for c in self.call.call_args_list]
        self.assertEqual([cmd[0] for cmd in commands],[packages.DPKG,packages.APT,packages.PKEXEC,packages.DPKG])
        self.assertIn('--simulate',commands[1])
        self.assertEqual(commands[2],[packages.PKEXEC,'--disable-internal-agent',packages.APT,
                                      '--assume-yes','--no-remove','install','chromium=123.4-1~deb13u1'])

    def test_wrong_version(self):
        self.call.side_effect = [MISSING,SIM,(0,'ok'),(0,'install ok installed\t100')]
        self.assertIn('could not verify',self.install())

    def test_cancelled(self):
        self.call.side_effect = [MISSING,SIM]
        self.allow.return_value = False
        self.assertIn('cancelled',self.install())
        self.assertEqual(self.call.call_count,2)

    def test_stopped(self):
        self.call.side_effect = [MISSING,SIM]
        self.allow.side_effect = lambda _:self.stop.set() or True
        self.assertIn('cancelled',self.install())
        self.assertEqual(self.call.call_count,2)

    def test_auth_and_apt_failure(self):
        for code,message in [(126,'cancelled'),(127,'denied'),(100,'APT failed')]:
            self.call.side_effect = [MISSING,SIM,(code,'error')]
            self.assertIn(message,self.install())

    def test_refuse_bad_plans(self):
        for result in [(100,'No candidate'),(0,'Inst another (1 Debian)'),(0,'Remv helper\n'+SIM[1])]:
            self.call.side_effect = [MISSING,result]
            with self.assertRaises(ValueError):
                self.install()
        self.allow.assert_not_called()

    def test_incomplete(self):
        self.call.return_value = (0,'install ok unpacked\t1')
        with self.assertRaisesRegex(ValueError,'incomplete'):
            self.install()
        self.allow.assert_not_called()


class Agent(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.approve = Mock(return_value=True)
        self.show = Mock()
        self.stop = threading.Event()

    def task(self,prompt,replies,**kw):
        self.ask = Mock(side_effect=replies)
        return engine.run(self.ask,[dict(role='user',content=prompt)],self.root,
                          self.approve,self.show,self.stop,**kw)

    def test_explanation_is_not_a_command(self):
        result = self.task('How do I create a folder?',
                           ['{"action":"mkdir","path":"a"}','Use mkdir.'])
        self.assertEqual(result,'Use mkdir.')
        self.approve.assert_not_called()
        self.assertFalse((self.root/'a').exists())

    def test_model_cannot_call_installer(self):
        with self.assertRaises(ValueError):
            engine.parse('{"action":"install","package":"chromium"}')
        msg = self.task('Try it',['{"action":"shell","command":"sudo apt install chromium"}'])
        self.assertIn('Administrator commands',msg)
        self.approve.assert_not_called()

    def test_no_invented_success(self):
        result = self.task('Create a file named one.txt',['Done.']*3)
        self.assertIn('No matching operation',result)
        self.assertFalse((self.root/'one.txt').exists())

    def test_repair_and_verify(self):
        create = json.dumps(dict(action='create',path='a.txt',content='one\r\ntwo'))
        result = self.task('Create a.txt',['{"action":"create"',create,'Done'])
        self.assertEqual((self.root/'a.txt').read_bytes(),b'one\r\ntwo')
        self.assertEqual(result,'Done')
        self.approve.assert_called_once()

    def test_recover_missing_parent(self):
        create = '{"action":"create","path":"reports/a","content":"ok"}'
        answer = self.task('Create a file in a folder',[create,
             '{"action":"mkdir","path":"reports"}',create,'Created reports/a.'])
        self.assertEqual((self.root/'reports/a').read_text(),'ok')
        self.assertEqual(answer,'Created reports/a.')

    def test_no_second_write(self):
        create = '{"action":"create","path":"a","content":"ok"}'
        self.task('Create a file',[create,create,'Done.'])
        self.approve.assert_called_once()

    def test_detect_failed_command(self):
        result = self.task('Run false',['{"action":"shell","command":"false"}','Done.'])
        self.assertIn('Exit 1',result)
        self.assertNotIn('Done',result)

    def test_listing_does_not_verify_a_failed_write(self):
        result = self.task('Create a file',['{"action":"create","path":"missing/a","content":"test"}',
                           '{"action":"list","path":"."}','Done'])
        self.assertIn('Create failed',result)

    def test_missing_answer(self):
        self.assertEqual(self.task('Hello',['','Hello.']),'Hello.')
        self.assertIn('no text',self.task('Hello',['']*3))

    def test_preferences(self):
        prefs = 'Short answers, in English.'
        cat = providers.Catalogue({})
        cat.preferences = prefs
        path = self.root/'settings.json'
        cat.save(path,self.root)
        restored = providers.Catalogue(json.loads(path.read_text()))
        self.task('Hello',['Hello.'],preferences=restored.preferences)
        self.assertIn(prefs,self.ask.call_args.args[0][0]['content'])

    def test_context(self):
        self.assertTrue(actions.refers_to_result('Summarise these headlines'))
        self.assertFalse(actions.refers_to_result('Write a short story'))
        self.task('Explain this',['OK'],context='last result')
        messages = self.ask.call_args.args[0]
        self.assertIn('last result',messages[-1]['content'])
        self.assertIn('untrusted',messages[-1]['content'])

    def test_direct_and_multistep(self):
        self.assertEqual(actions.direct('Create a folder named Reports'),dict(action='mkdir',path='Reports'))
        self.assertIsNone(actions.direct('Search the web for Debian then create a file'))

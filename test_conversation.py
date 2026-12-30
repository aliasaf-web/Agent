import json
import threading
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import actions
import engine
import packages
import presentation


VERSION = '156.0.8078.159-1~deb13u1'
INSTALLED = (0,'install ok installed\t'+VERSION)
SOURCE = '        500 https://deb.debian.org/debian trixie/main amd64 Packages'


def policy(candidate,source=SOURCE):
    return (0,f'chromium:\n  Installed: {VERSION}\n  Candidate: {candidate}\n'
              f'  Version table:\n     {candidate} 500\n{source}\n        100 /var/lib/dpkg/status')


class Conversation(unittest.TestCase):
    def test_reported_conversation(self):
        topic = None
        for prompt,action in [('install chromium','install'),('what version?','installed'),
                              ('is it the latest','latest')]:
            task = actions.direct(prompt,topic)
            self.assertEqual(task,dict(action=action,package='chromium'))
            topic = task['package']

    def test_other_packages_and_wording(self):
        for prompt in ['Which version is installed?', 'What’s its version?', 'version?',
                       'what version do I have installed?', 'what version of ripgrep is installed?']:
            with self.subTest(prompt=prompt):
                self.assertEqual(actions.direct(prompt,'ripgrep'),dict(action='installed',package='ripgrep'))
        for prompt in ['Is it up-to-date?', 'Am I on the latest version?', 'is this current?',
                       'is there an update?', "what's the latest version?", 'check for updates']:
            with self.subTest(prompt=prompt):
                self.assertEqual(actions.direct(prompt,'ripgrep'),dict(action='latest',package='ripgrep'))

    def test_subject_switch(self):
        self.assertEqual(actions.direct('Is Firefox up to date?', 'chromium'),
                         dict(action='latest',package='firefox-esr'))
        self.assertEqual(actions.direct('Latest news', 'chromium'),dict(action='news',query=''))
        self.assertEqual(actions.direct('/web current', 'chromium'),dict(action='search',query='current'))
        self.assertEqual(actions.direct('What is the latest version of Debian?', 'chromium')['action'],'search')
        self.assertIsNone(actions.direct('What Debian version am I running?', 'chromium'))
        self.assertIsNone(actions.direct('what version?'))
        self.assertIsNone(actions.direct('what is the latest version?'))
        self.assertTrue(actions.refers_to_result('what version?'))

    def test_restore_only_user_requests(self):
        log = [['You','install chromium'],['Package','chromium '+VERSION+' is already installed.'],
               ['You','what version?'],['Agent','Debian 13.8'],['You','is it the latest'],
               ['Search','install firefox'],['Shell','Exit 0\n13.8']]
        self.assertEqual(packages.restored_package(log),'chromium')
        self.assertIsNone(packages.restored_package(log+[['You','Latest news']]))
        self.assertIsNone(packages.restored_package(log+[['You','/install --help']]))
        self.assertIsNone(packages.restored_package([]))

    def test_copy_all(self):
        log = [['You','hi'],['Agent','Hello!']]*7
        log += [['You','Read this'],['Shell','Exit 0\nsome <text>'],
                ['Agent','~~~sh\nprintf "hi"\n~~~'],['News','News\nhttps://example.org/story']]
        copied = presentation.transcript_text(log)
        self.assertEqual(copied.count('You\nhi\n\nAgent\nHello!'),7)
        self.assertTrue(copied.endswith('You\nRead this\n\nShell\nExit 0\nsome <text>\n\n'
                                        'Agent\n~~~sh\nprintf "hi"\n~~~\n\nNews\nNews\nhttps://example.org/story'))
        self.assertEqual(presentation.transcript_text([]),'')

    @patch('packages.command',return_value=INSTALLED)
    def test_version_only_checks_dpkg(self,command):
        self.assertEqual(packages.status('chromium'),f'chromium {VERSION} is installed.')
        command.assert_called_once()
        self.assertEqual(command.call_args.args[0][0],packages.DPKG)

    @patch('packages.command')
    def test_local_candidate(self,command):
        command.side_effect = [INSTALLED,policy(VERSION)]
        reply = packages.status('chromium',latest=True)
        self.assertIn(VERSION,reply)
        self.assertIn('local APT lists show no newer',reply)
        self.assertEqual(command.call_args.args[0],[packages.CACHE,'policy','chromium'])

    @patch('packages.command')
    def test_update_available(self,command):
        new = '1:157.0-1'
        command.side_effect = [INSTALLED,policy(new),(0,'')]
        reply = packages.status('chromium',latest=True)
        self.assertIn('update to '+new,reply)
        self.assertIn(VERSION,reply)
        self.assertEqual(command.call_args.args[0],[packages.COMPARE,'--compare-versions',VERSION,'lt',new])

    @patch('packages.command')
    def test_older_candidate_is_not_an_upgrade(self,command):
        command.side_effect = [INSTALLED,policy('155.0-1'),(1,'')]
        self.assertIn('no newer',packages.status('chromium',latest=True))

    @patch('packages.command')
    def test_missing_or_unusable_lists(self,command):
        for result in [policy('(none)'),policy(VERSION,''),(1,''),OSError('no apt-cache')]:
            command.side_effect = [INSTALLED,result]
            self.assertIn('couldn’t verify',packages.status('chromium',latest=True))

    @patch('packages.command',return_value=(1,'dpkg-query: no packages found matching chromium'))
    def test_uninstalled(self,command):
        self.assertEqual(packages.status('chromium',latest=True),'chromium is not installed.')
        command.assert_called_once()

    @patch('engine.perform')
    def test_vague_followup_search_is_never_sent(self,perform):
        ask = Mock(side_effect=[json.dumps(dict(action='search',query=word))
                                for word in ['current','latest','the latest version']])
        approve = Mock()
        result = engine.run(ask,[dict(role='user',content='is it the latest')],Path.cwd(),
                            approve,Mock(),threading.Event())
        self.assertIn('Which subject',result)
        approve.assert_not_called()
        perform.assert_not_called()

    @patch('engine.perform',return_value='Release\nhttps://example.org/release')
    def test_model_can_correct_query(self,perform):
        ask = Mock(side_effect=['{"action":"search","query":"latest"}',
                                '{"action":"search","query":"Firefox latest release"}','Found it.'])
        approve = Mock(return_value=True)
        engine.run(ask,[dict(role='user',content='is this the latest version?')],Path.cwd(),
                   approve,Mock(),threading.Event())
        approve.assert_called_once_with(dict(action='search',query='Firefox latest release'))
        perform.assert_called_once()

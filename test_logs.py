"""The system log: probed source, plain-word filter, no silent guess."""
import os
from pathlib import Path
import subprocess
import tempfile
import threading
import unittest
from unittest.mock import patch

import logs


def done(code=0,out=''):
    return subprocess.CompletedProcess(['journalctl'],code,stdout=out,stderr='')


class Logs(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.text = self.root/'syslog'
        self.text.write_text('\n'.join([
            'Jan  1 10:00:01 host kernel: eth0 link is up',
            'Jan  1 10:00:02 host NetworkManager[812]: device wlan0 disconnected',
            'Jan  1 10:00:03 host systemd[1]: Started Session 4 of user',
            'Jan  1 10:00:04 host NetworkManager[812]: device wlan0 connected',
        ])+'\n')
        text = patch.object(logs,'TEXT',(str(self.text),))
        text.start()
        self.addCleanup(text.stop)
        logs.reset()
        self.addCleanup(logs.reset)

    def test_source_is_probed_not_assumed(self):
        with patch.object(logs,'journal',return_value=''):
            self.assertEqual(logs.source(),'syslog log')
            self.assertTrue(logs.available())
        logs.reset()
        with patch.object(logs,'journal_ok',return_value=True):
            self.assertEqual(logs.source(),'system journal')
        logs.reset()
        with patch.object(logs,'journal',return_value=''),patch.object(logs,'TEXT',('/nope',)), \
             patch.object(logs,'dmesg',return_value=''):
            self.assertFalse(logs.available())
            with self.assertRaises(ValueError) as caught:
                logs.read('')
            self.assertIn('No readable system log',str(caught.exception))

    def test_a_journal_that_cannot_be_read_is_not_offered(self):
        with patch.object(logs,'journal',return_value='/usr/bin/journalctl'),\
                patch.object(logs.subprocess,'run',return_value=done(1,'')):
            logs.reset()
            self.assertFalse(logs.journal_ok())
            self.assertEqual(logs.source(),'syslog log')
        logs.reset()
        with patch.object(logs,'journal',return_value='/usr/bin/journalctl'),\
                patch.object(logs.subprocess,'run',return_value=done(0,'')):
            self.assertTrue(logs.journal_ok())

    def test_the_filter_is_a_plain_substring(self):
        with patch.object(logs,'journal_ok',return_value=False):
            result = logs.read('wlan0')
        self.assertIn('2 of the 4 entries',result)
        self.assertIn('device wlan0 connected',result)
        self.assertNotIn('Started Session',result)

    def test_two_words_must_both_match(self):
        with patch.object(logs,'journal_ok',return_value=False):
            self.assertIn('1 of the 4 entries',logs.read('wlan0 disconnected'))
            missing = logs.read('wlan0 printer')
        self.assertIn('No entry in the 4 lines',missing)
        self.assertIn('“printer”',missing)

    def test_an_empty_filter_returns_the_latest_entries(self):
        with patch.object(logs,'journal_ok',return_value=False):
            result = logs.read('')
        self.assertIn('4 of the 4 entries',result)
        self.assertIn('eth0 link is up',result)

    def test_a_pattern_in_the_query_is_only_text(self):
        with patch.object(logs,'journal_ok',return_value=False):
            result = logs.read('.*')
        self.assertIn('No entry',result)

    def test_the_journal_is_used_when_it_answers(self):
        out = '2027-01-01T10:00:00 host systemd[1]: Started NetworkManager\n'
        with patch.object(logs,'journal',return_value='/usr/bin/journalctl'),\
                patch.object(logs,'journal_ok',return_value=True),\
                patch.object(logs.subprocess,'run',return_value=done(0,out)) as run:
            result = logs.read('networkmanager')
        self.assertIn('system journal',result)
        self.assertIn('Started NetworkManager',result)
        command = run.call_args.args[0]
        self.assertEqual(command[0],'/usr/bin/journalctl')
        self.assertNotIn('--lines',str(command))
        self.assertNotIn('--grep',command)
        self.assertEqual(run.call_args.kwargs['env']['LC_ALL'],'C')

    def test_a_silent_journal_falls_back_to_the_text_log(self):
        for failure in (done(1,''), OSError(2,'missing'), subprocess.TimeoutExpired(['j'],20)):
            if isinstance(failure,Exception):
                runner = patch.object(logs.subprocess,'run',side_effect=failure)
            else:
                runner = patch.object(logs.subprocess,'run',return_value=failure)
            with patch.object(logs,'journal',return_value='/usr/bin/journalctl'),\
                    patch.object(logs,'journal_ok',return_value=True),runner:
                result = logs.read('wlan0')
            self.assertIn('syslog log',result)
            self.assertIn('2 of the 4 entries',result)

    def test_the_whole_log_is_returned(self):
        self.text.write_text(''.join(f'line {number} syslog\n' for number in range(4000)))
        with patch.object(logs,'journal_ok',return_value=False):
            self.assertEqual(len(logs.read('',count='73').splitlines()),74)
            result = logs.read('',count='all')
        self.assertIn('4000 of the 4000 entries',result)
        self.assertEqual(len(result.splitlines()),4001)

    def test_terms_are_plain(self):
        self.assertEqual(logs.terms('  wlan0\tERROR\n'),['wlan0','error'])
        self.assertEqual(len(logs.terms(' '.join(str(n) for n in range(20)))),20)
        self.assertEqual(logs.terms('a\x00b c'),['ab','c'])

    def test_stop_is_honoured(self):
        stop = threading.Event()
        stop.set()
        with patch.object(logs,'journal_ok',return_value=False):
            self.assertEqual(logs.read('',stop),'Stopped')


if __name__=='__main__':
    unittest.main()

"""A reviewed command runs confined when this system can provide a sandbox."""
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch

import engine
import sandbox


def pairs(args,flag):
    return [args[index+1:index+3] for index,value in enumerate(args) if value==flag]


class Shape(unittest.TestCase):
    def test_read_only_system_and_writable_workspace(self):
        args = sandbox.build(['/bin/sh','-c','pwd'],'/tmp',binary_path='/usr/bin/bwrap')
        self.assertEqual(args[0],'/usr/bin/bwrap')
        self.assertEqual(args[-4:],['--','/bin/sh','-c','pwd'])
        self.assertIn('--clearenv',args)
        self.assertEqual(args[args.index('--cap-drop')+1],'ALL')
        self.assertIn(['/tmp','/tmp'],pairs(args,'--bind'))
        self.assertEqual(args[args.index('--chdir')+1],'/tmp')
        self.assertEqual(args[args.index('--tmpfs')+1],'/tmp')
        self.assertIn(['/usr','/usr'],pairs(args,'--ro-bind'))
        self.assertIn(['HOME','/tmp'],pairs(args,'--setenv'))
        # The reviewed command uses a private network and its own process group.
        self.assertIn('--unshare-net',args)
        self.assertIn('--unshare-pid',args)

    def test_a_read_only_run_cannot_write_the_workspace(self):
        writable = sandbox.build(['/bin/true'],'/tmp',binary_path='/usr/bin/bwrap')
        locked = sandbox.build(['/bin/true'],'/tmp',binary_path='/usr/bin/bwrap',read_only=True)
        self.assertIn(['/tmp','/tmp'],pairs(writable,'--bind'))
        self.assertNotIn(['/tmp','/tmp'],pairs(locked,'--bind'))
        self.assertIn(['/tmp','/tmp'],pairs(locked,'--ro-bind'))
        self.assertEqual(locked[-1],'/bin/true')

    def test_the_read_only_probe_must_fail_to_write(self):
        sandbox.reset()
        self.addCleanup(sandbox.reset)
        cases = [(Mock(returncode=0),True),(Mock(returncode=9),False)]
        for probe,expected in cases:
            with self.subTest(returncode=probe.returncode):
                sandbox.reset()
                with patch('sandbox.binary',return_value='/usr/bin/bwrap'), \
                     patch('sandbox.subprocess.run',
                           side_effect=[Mock(returncode=0),probe]) as run:
                    self.assertIs(sandbox.readonly(),expected)
                    self.assertIs(sandbox.readonly(),expected)
                    self.assertEqual(run.call_count,2)
                    probed = run.call_args.args[0]
                    workspace = probed[probed.index('--chdir')+1]
                    self.assertIn([workspace,workspace],pairs(probed,'--ro-bind'))
                    self.assertNotIn([workspace,workspace],pairs(probed,'--bind'))

    def test_no_probe_without_a_sandbox(self):
        sandbox.reset()
        self.addCleanup(sandbox.reset)
        with patch('sandbox.binary',return_value=None):
            self.assertFalse(sandbox.readonly())
        self.assertFalse(sandbox.readonly())

    def test_missing_binary_means_no_sandbox(self):
        sandbox.reset()
        self.addCleanup(sandbox.reset)
        with patch('sandbox.binary',return_value=None):
            self.assertFalse(sandbox.available())
            self.assertEqual(sandbox.name(),'')
            self.assertIsNone(sandbox.wrap(['/bin/sh','-c','pwd'],'/tmp'))

    def test_working_sandbox_is_detected_once(self):
        sandbox.reset()
        self.addCleanup(sandbox.reset)
        with patch('sandbox.binary',return_value='/usr/bin/bwrap'), \
             patch('sandbox.subprocess.run',return_value=Mock(returncode=0)) as run:
            self.assertEqual(sandbox.name(),'bubblewrap')
            self.assertTrue(sandbox.available())
            self.assertTrue(sandbox.available())
            self.assertEqual(run.call_count,1)
            self.assertEqual(sandbox.wrap(['/bin/true'],'/tmp')[0],'/usr/bin/bwrap')

    def test_older_bubblewrap_falls_back_to_reduced_isolation(self):
        sandbox.reset()
        self.addCleanup(sandbox.reset)
        results = [Mock(returncode=1),Mock(returncode=0)]
        with patch('sandbox.binary',return_value='/usr/bin/bwrap'), \
             patch('sandbox.subprocess.run',side_effect=results):
            self.assertIn('without cgroup',sandbox.name())
            args = sandbox.wrap(['/bin/true'],'/tmp')
        self.assertNotIn('--unshare-cgroup-try',args)
        self.assertIn('--unshare-pid',args)

    def test_a_failing_self_test_disables_the_sandbox(self):
        sandbox.reset()
        self.addCleanup(sandbox.reset)
        for failure in (Mock(returncode=1),OSError('no namespaces')):
            with self.subTest(failure=failure):
                sandbox.reset()
                style = dict(side_effect=failure) if isinstance(failure,Exception) else \
                        dict(return_value=failure)
                with patch('sandbox.binary',return_value='/usr/bin/bwrap'), \
                     patch('sandbox.subprocess.run',**style):
                    self.assertEqual(sandbox.name(),'')
                    self.assertIsNone(sandbox.wrap(['/bin/true'],'/tmp'))


class Shell(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.stop = threading.Event()

    def test_wrapped_arguments_are_used(self):
        def wrap(argv,root,read_only=False,path=None):
            return ['/usr/bin/env','INSIDE_SANDBOX=1']+list(argv)
        with patch.object(sandbox,'wrap',side_effect=wrap) as called:
            result = engine.shell('printf %s "$INSIDE_SANDBOX"',self.root,self.stop)
        self.assertEqual(result,'Exit 0\n1')
        self.assertEqual(called.call_args.args[0],['/bin/sh','-c','printf %s "$INSIDE_SANDBOX"'])

    def test_without_a_sandbox_the_command_still_runs(self):
        with patch.object(sandbox,'wrap',return_value=None):
            self.assertEqual(engine.shell('printf ok',self.root,self.stop),'Exit 0\nok')

    def test_a_confined_failure_says_why_it_may_have_failed(self):
        wrapper = ['/bin/sh','-c','exit 3']
        with patch.object(sandbox,'wrap',return_value=wrapper):
            text = engine.shell('true',self.root,self.stop)
        self.assertIn('Exit 3',text)
        self.assertIn('Ran in a sandbox',text)

    def test_an_unconfined_failure_adds_no_note(self):
        with patch.object(sandbox,'wrap',return_value=None):
            text = engine.shell('exit 3',self.root,self.stop)
        self.assertEqual(text,'Exit 3\n')

    def test_the_switch_turns_confinement_off(self):
        sandbox.reset()
        self.addCleanup(sandbox.reset)
        with patch.object(sandbox,'available',return_value=True), \
             patch.dict('os.environ',{'AGENT_SANDBOX':'0'}):
            self.assertFalse(sandbox.enabled())
            self.assertIsNone(sandbox.wrap(['/bin/true'],'/tmp'))
        with patch.object(sandbox,'available',return_value=True), \
             patch.dict('os.environ',{'AGENT_SANDBOX':''}):
            self.assertTrue(sandbox.enabled())
            self.assertIsNotNone(sandbox.wrap(['/bin/true'],'/tmp'))

    def test_system_info_reports_the_sandbox(self):
        with patch.object(sandbox,'name',return_value='bubblewrap'):
            self.assertIn('Shell sandbox: bubblewrap',
                          engine.perform(dict(action='system_info'),self.root,self.stop))
        with patch.object(sandbox,'name',return_value=''):
            self.assertIn('Shell sandbox: none detected',
                          engine.perform(dict(action='system_info'),self.root,self.stop))


if __name__ == '__main__':
    unittest.main()

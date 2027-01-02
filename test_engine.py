import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch
import engine as e


class Test(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.stop = threading.Event()

    def act(self, **kw):
        return e.perform(kw,self.root,self.stop)

    def test_loop(self):
        calls = []
        answers = iter(['{"action":"create","path":"a","content":"abc"}',
                        '{"action":"read","path":"a"}','Done'])
        def ask(messages):
            calls.append(messages[-1]['content'])
            return next(answers)
        result = e.run(ask,[],self.root,lambda t:True,lambda *_:None,self.stop)
        self.assertEqual(result,'Done')
        self.assertIn('abc',calls[-1])
        with self.assertRaises(FileExistsError):
            self.act(action='create',path='a',content='new')
        self.assertEqual(self.act(action='list',path='.'),'a')

    def test_denied(self):
        e.run(lambda _: '{"action":"shell","command":"touch a","write":"true"}',[],self.root,
              lambda _:False,lambda *_:None,self.stop)
        self.assertFalse((self.root/'a').exists())

    def test_escape(self):
        (self.root/'outside').symlink_to(self.root.parent)
        for path in ('../a','outside/a','/etc/hosts'):
            with self.assertRaises(ValueError):
                self.act(action='read',path=path)

    def test_stop(self):
        self.stop.set()
        self.assertIsNone(e.run(None,[],self.root,None,None,self.stop))

    def test_no_action_limit(self):
        # Twenty steps, where the old default stopped at 24 and paused at 8.
        replies = iter(['{"action":"mkdir","path":"step%d"}'%i for i in range(20)]+['All done'])
        steps = []
        answer = e.run(lambda _:next(replies),[],self.root,lambda t:True,lambda *_:None,
                       self.stop,progress=steps.append)
        self.assertEqual(answer,'All done')
        self.assertEqual(steps,list(range(1,21)))
        self.assertTrue((self.root/'step19').is_dir())

    def test_records_are_kept_whole_and_older_turns_are_reported(self):
        # A verified record is never cut in half, however long it is.
        big = 'verified line\n'*20_000
        receipts = [(dict(action='system_info'),big)]
        history = e.conversation.remember([dict(role='user',content='check it')],'Checked.',receipts)
        self.assertIn(big.strip().splitlines()[-1],history[-1]['evidence'])
        self.assertGreater(len(history[-1]['evidence']),len(big))
        # When older turns do not fit, the model is told instead of guessing.
        seen = {}
        def ask(messages):
            seen['prompt'] = messages[0]['content']
            return 'Fine'
        long = [dict(role='user' if i%2==0 else 'assistant',content=f'turn {i} '+'x'*4000)
                for i in range(40)]
        e.run(ask,long,self.root,lambda t:True,lambda *_:None,self.stop)
        self.assertIn('did not fit',seen['prompt'])

    def test_read_loop_stops_early(self):
        receipts = []
        answer = e.run(lambda _: '{"action":"list","path":"."}',[],self.root,
                       lambda _:True,lambda *_:None,self.stop,receipts=receipts)
        self.assertIn('repeating',answer)
        self.assertEqual(len(receipts),2)

    def test_command(self):
        self.assertEqual(self.act(action='shell',command='printf ok',write='false'),'Exit 0\nok')
        # No time wall: a command that takes its time is allowed to finish.
        started = time.monotonic()
        self.assertEqual(self.act(action='shell',command='sleep 2; printf done',write='false'),
                         'Exit 0\ndone')
        self.assertGreaterEqual(time.monotonic()-started,2)

    def test_reject(self):
        for value in ('{"action":"remove"}','{"action":"read","path":12}'):
            with self.assertRaises(ValueError):
                e.parse(value)
        with self.assertRaises(ValueError):
            e.chat('http://example.org','m','key',[])

    def test_provider(self):
        with patch('engine.build_opener') as op:
            req = op.return_value.open
            req.return_value.__enter__.return_value.read.return_value = b'{"choices":[{"message":{"content":"Hello"}}]}'
            self.assertEqual(e.chat('http://localhost:11434/v1','test','abc',[]),'Hello')
            request = req.call_args.args[0]
            self.assertEqual(request.full_url,'http://localhost:11434/v1/chat/completions')
            self.assertEqual(request.get_header('Authorization'),'Bearer abc')

    def test_search(self):
        p = e.Results()
        p.feed('<a class="result__a" href="//duckduckgo.com/l/?uddg=https%3A%2F%2Fexample.org">A <b>link</b></a>')
        self.assertEqual(p.items,[['https://example.org','A link']])

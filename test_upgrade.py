import json
import tempfile
import threading
import unittest
from pathlib import Path
from urllib.error import HTTPError
from unittest.mock import Mock, patch
import actions
import storage
import engine
import permissions


class Upgrade(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.stop = threading.Event()

    def test_exact_folder_request(self):
        downloads = self.root/'Téléchargements'
        downloads.mkdir()
        (downloads/'photos').mkdir()
        (downloads/'readme').write_text('abc')
        for text in ('tell me what is in my downloads folder','What’s in my Downloads folder?', '/list Downloads'):
            task = actions.direct(text)
            t,root = actions.target(task,self.root/'workspace',dict(Downloads=downloads))
            self.assertEqual(t['action'],'list')
            result = actions.listing(actions.local_folder(t,root))
            self.assertIn('readme   ·   3 B',result)
            self.assertIn('photos   ·   Folder',result)

    def test_isolation(self):
        outside = self.root.parent
        for cmd in ['/list ../','/read ../file','/mkdir ../new']:
            with self.assertRaises(ValueError):
                actions.local_folder(actions.direct(cmd),self.root)
        t,r = actions.target(actions.direct('/read Downloads'), self.root,dict(Downloads=outside))
        self.assertEqual(r,self.root)
        self.assertIsNone(actions.direct('explain how to configure downloads'))
        with self.assertRaises(ValueError):
            actions.direct('/unknown local-data')

    def test_single_input(self):
        for prompt, expected in [
            ('tell me the latest news', ''),
            ('Latest news about Debian', 'Debian'),
            ('What are the latest UK headlines?', 'UK'),
            ('Please show me today’s news', ''),
            ('Sports news', 'Sports'),
            ('/news football', 'football'),
        ]:
            with self.subTest(prompt=prompt):
                self.assertEqual(actions.direct(prompt), dict(action='news',query=expected))
        for prompt in ("Who won yesterday's match?",'What is the latest version of Debian?',
                       'What’s the weather in London?', 'Who is the current UK prime minister?'):
            with self.subTest(prompt=prompt):
                self.assertEqual(actions.direct(prompt)['action'],'search')
        for prompt in ('/web Debian','search the web for Debian','look up Debian online',
                       'Can you search online for Debian?'):
            self.assertEqual(actions.direct(prompt),dict(action='search',query='Debian'))
        self.assertEqual(actions.direct('/read note')['action'],'read')
        self.assertEqual(actions.direct('Show my downloads'),dict(action='list',path='Downloads'))

    def test_ordinary_chat(self):
        for prompt in ('', 'What is fake news?', 'Explain how web search works',
                       'Write a story about the news', 'Create a document',
                       'What is the latest file in my Downloads?', 'What is the current folder?',
                       'Summarize these headlines', 'Who won the Battle of Hastings?'):
            with self.subTest(prompt=prompt):
                self.assertIsNone(actions.direct(prompt))

    def test_file_type_request(self):
        (self.root/'notes.PDF').touch()
        (self.root/'old.pdf.bak').touch()
        (self.root/'folder.pdf').mkdir()
        task = actions.direct('Find my PDF files')
        self.assertEqual(engine.perform(task,self.root,self.stop),'notes.PDF')

    def test_file_operations(self):
        def act(cmd):
            return engine.perform(actions.direct(cmd),self.root,self.stop)
        act('/mkdir Reports')
        with self.assertRaises(FileExistsError):
            act('/mkdir Reports')
        (self.root/'Reports/one.TXT').write_text('test')
        self.assertEqual(act('/find .txt'),'Reports/one.TXT')
        self.assertIn('4 B',act('/info Reports/one.TXT'))
        self.assertEqual(act('/read Reports/one.TXT'),'test')

    def test_ask_always_overrides_shortcuts_for_direct_and_model_tools(self):
        ask = permissions.Policy('ask',self.root,dict(local=True,web=True,shell=True))
        for name in engine.FIELDS:
            t = dict(action=name)
            self.assertFalse(ask.automatic(t,False,self.root))
            self.assertFalse(ask.automatic(t,True,self.root))

    def test_503(self):
        unavailable = HTTPError('https://example.com',503,'Unavailable',{},None)
        ask = Mock(side_effect=[unavailable,unavailable,'Done'])
        with patch.object(self.stop,'wait',return_value=False):
            self.assertEqual(engine.retry(ask,[],self.stop,Mock()),'Done')
        self.assertEqual(ask.call_count,3)
        self.assertNotIn('key',engine.provider_error(503))
        self.assertIn('key',engine.provider_error(401))

    def test_no_replay(self):
        ask = Mock(side_effect=['{"action":"mkdir","path":"folder"}',
                               HTTPError('https://example.com',503,'Unavailable',{},None),'OK'])
        approve = Mock(return_value=True)
        with patch.object(self.stop,'wait',return_value=False):
            self.assertEqual(engine.run(ask,[],self.root,approve,Mock(),self.stop),'OK')
        approve.assert_called_once()
        self.assertTrue((self.root/'folder').is_dir())

    def test_unauthorized(self):
        ask = Mock(side_effect=HTTPError('https://example.com',401,'Denied',{},None))
        with self.assertRaises(HTTPError):
            engine.retry(ask,[],self.stop,Mock())
        ask.assert_called_once()

    def test_news_fallback(self):
        with patch('actions.feed',side_effect=[OSError(),'Results']) as feed:
            self.assertEqual(actions.news(''),'Results')
            self.assertIn('news.google.com',feed.call_args.args[0])

    def test_web_fallback(self):
        with patch('engine.build_opener',side_effect=OSError()),patch('actions.feed',return_value='Test result\nhttps://example.org/test') as feed:
            self.assertEqual(engine.search('test'),'Test result\nhttps://example.org/test')
            self.assertIn('bing.com',feed.call_args.args[0])

    def test_rss(self):
        with patch('actions.build_opener') as op:
            op.return_value.open.return_value.__enter__.return_value.read.return_value = b"""<rss><channel>
            <item><title>Example</title><pubDate>Tue, 09 Dec 2025 12:34:00 GMT</pubDate><link>https://example.org</link></item>
            <item><title>Ignore</title><link>file:///test</link></item></channel></rss>"""
            result = actions.news('Debian')
            self.assertIn('12:34 UTC',result)
            self.assertNotIn('Ignore',result)

    def test_snapshots(self):
        with patch('storage.DATA',self.root):
            for kind,data in [('profiles',storage.profile('http://localhost:11434/v1','test')),
                              ('chats',{'log':[['You','hello']],'history':[],'provider':''})]:
                path = storage.save(kind,data)
                self.assertEqual(path.stat().st_mode & 0o777,0o600)
                self.assertEqual(next(storage.items(kind))[2],data)
                self.assertNotIn('key',json.loads(path.read_text()))
                path.unlink()
                self.assertEqual(list(storage.items(kind)),[])
            with self.assertRaises(ValueError):
                storage.profile('https://example.org?key=secret','test')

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

    def test_routes(self):
        self.assertEqual(actions.direct('tell me the latest news'),dict(action='news',query=''))
        self.assertEqual(actions.direct('latest news about football')['query'],'football')
        self.assertEqual(actions.direct('Debian','Web')['action'],'search')
        self.assertEqual(actions.direct('search the web for Debian')['query'],'Debian')
        self.assertEqual(actions.direct('/read note','Web')['action'],'read')
        self.assertEqual(actions.direct('','News')['query'],'')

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

    def test_no_auto_approval_for_model_or_writes(self):
        enabled = dict(local=True,web=True)
        for name in engine.FIELDS:
            t = dict(action=name)
            self.assertFalse(actions.auto_allowed(t,False,enabled))
            self.assertEqual(actions.auto_allowed(t,True,enabled),name in ('list','search','news'))
            self.assertFalse(actions.auto_allowed(t,True,dict(local=False,web=False)))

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
        with patch('engine.build_opener',side_effect=OSError()),patch('actions.feed',return_value='links') as feed:
            self.assertEqual(engine.search('test'),'links')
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

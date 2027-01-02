import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import providers as pv
import toolkit


class Providers(unittest.TestCase):
    def setUp(self):
        self.saved = dict(url='https://generativelanguage.googleapis.com/v1beta/openai/',
                          model='gemini-3.5-flash-lite')
        self.db = pv.Catalogue(self.saved)
        self.p = self.db.providers['gemini']
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.config = Path(tmp.name)/'settings.json'

    def test_order_and_migration(self):
        self.assertEqual(list(self.db.providers),
            ['gemini','openai','claude','compatible','anthropic','local'])
        self.assertEqual(self.db.active,['gemini',self.saved['model']])
        self.assertTrue(self.p['enabled'])
        self.assertFalse(self.p['stored'])

    def test_legacy_custom(self):
        profiles = [dict(url=f'https://{host}.example.org/v1',model='m') for host in ['a','b']]
        db = pv.Catalogue({},profiles)
        self.assertEqual(len(list(db.groups())),2)
        self.assertEqual(db.providers['compatible']['url'],profiles[0]['url'])

    def test_persistence(self):
        self.p['models'] = ['B','a']
        self.db.select(['gemini','B'])
        self.db.stars = [['gemini','a']]
        self.db.save(self.config,'/tmp')
        restored = pv.Catalogue(json.loads(self.config.read_text()))
        self.assertEqual(restored.active,['gemini','B'])
        self.assertEqual(restored.stars,self.db.stars)
        self.assertEqual(restored.recent,self.db.recent)
        self.assertEqual(restored.providers['gemini']['models'],['B','a'])
        self.assertEqual(self.config.stat().st_mode & 0o777,0o600)

    def test_disable_and_search(self):
        self.db.select(self.db.active)
        self.db.stars = [self.db.active]
        self.assertEqual([name for name,_ in self.db.groups('FLASH')],['Favourites','Recent','Gemini'])
        self.db.update('gemini',dict(self.p,enabled=False))
        self.assertFalse(self.db.active)
        self.assertFalse(list(self.db.groups()))

    def test_switch_endpoint(self):
        self.db.update('compatible',dict(pv.spec('compatible','https://a.example.org'),enabled=True,models=['same']))
        self.db.select(['compatible','same'])
        self.db.stars = [self.db.active]
        self.db.update('compatible',dict(pv.spec('compatible','https://b.example.org'),enabled=True,models=['same']))
        self.assertEqual([self.db.active,self.db.stars,self.db.recent],[[],[],[]])

    def test_history_consent(self):
        self.assertFalse(pv.needs_consent(['hello'],self.saved['url'],self.p))
        self.assertFalse(pv.needs_consent([],self.saved['url'],self.db.providers['local']))
        self.assertTrue(pv.needs_consent(['hello'],pv.identity(self.p),self.db.providers['claude']))
        self.assertFalse(pv.needs_consent(['hello'],pv.identity(self.p),self.p))

    def test_endpoint(self):
        for u in ('http://example.org','https://a.example?key=x','https://name@a.example',
                  'https://a.example/#x','http://localhost:80000',''):
            with self.assertRaises(ValueError):
                pv.endpoint(u)
        self.assertEqual(pv.endpoint('http://localhost:11434/v1/'),'http://localhost:11434/v1')

    def test_keyring_restart(self):
        fake = {}
        def execute(args,**opts):
            self.assertNotIn('demo-key',repr(args))
            if args[1]=='store':
                fake[args[-1]] = opts['input']
            if args[1]=='clear':
                del fake[args[-1]]
            return subprocess.CompletedProcess(args,0,fake.get(args[-1],''))
        with patch('providers.subprocess.run',side_effect=execute):
            keys = pv.Keyring()
            self.assertTrue(keys.store(self.p,'demo-key'))
            self.db.save(self.config,'/tmp')
            self.assertNotIn('demo-key',self.config.read_text())
            restored = pv.Catalogue(json.loads(self.config.read_text()))
            p = restored.providers['gemini']
            keys = pv.Keyring()
            self.assertEqual(keys.read(p),'demo-key')
            self.assertEqual(keys.read(self.db.providers['local']),'')
            keys.forget(p)
            self.assertFalse(fake)
            with self.assertRaises(ValueError):
                keys.read(p)

    def test_no_keyring(self):
        keys = pv.Keyring()
        with patch('providers.subprocess.run',side_effect=OSError()):
            self.assertFalse(keys.store(self.p,'demo-key'))
            self.assertEqual(keys.read(self.p),'demo-key')
            self.assertFalse(self.p['stored'])
            self.db.save(self.config,'/tmp')
            self.assertNotIn('demo-key',self.config.read_text())
            with self.assertRaises(ValueError):
                pv.Keyring().read(self.p)

    @patch('providers.request')
    def test_gemini_pages(self,req):
        req.side_effect = [dict(models=[dict(name='models/gemini',supportedGenerationMethods=['generateContent']),
                                       dict(name='models/embed',supportedGenerationMethods=['embedContent'])],
                                nextPageToken='next'),
                           dict(models=[dict(name='models/flash')])]
        self.assertEqual(pv.discover(self.p,'key'),['flash','gemini'])
        self.assertIn('/v1beta/models?',req.call_args.args[0])
        self.assertIn('pageToken=next',req.call_args.args[0])

    @patch('providers.request')
    def test_claude_pages(self,req):
        req.side_effect = [dict(data=[{'id':'a'}],has_more=True,last_id='a'),
                           dict(data=[{'id':'b'}],has_more=False)]
        self.assertEqual(pv.discover(self.db.providers['claude'],'key'),['a','b'])
        self.assertIn('/v1/models?after_id=a',req.call_args.args[0])

    @patch('providers.request')
    def test_no_pagination_loop(self,req):
        req.return_value = dict(data=[{'id':'a'}],has_more=True,last_id='a')
        with self.assertRaises(ValueError):
            pv.discover(self.db.providers['claude'],'key')
        self.assertEqual(req.call_count,2)

    @patch('providers.request')
    def test_compatible_and_local(self,req):
        req.return_value = dict(data=[dict(id='chat'),dict(id='chat')])
        for p in (self.db.providers['local'], pv.spec('compatible','https://example.org/v1'),
                  pv.spec('anthropic','https://example.org/v1'), self.db.providers['openai']):
            self.assertEqual(pv.discover(p,''),['chat'])
            self.assertTrue(req.call_args.args[0].endswith('/v1/models'))

    @patch('providers.build_opener')
    def test_messages(self,op):
        op.return_value.open.return_value.__enter__.return_value.read.return_value = b'{"content":[{"type":"text","text":"Done"}]}'
        for p in (self.db.providers['claude'],pv.spec('anthropic','https://example.org/v1')):
            result = pv.chat(p,'sonnet','abc',[dict(role='system',content='prompt'),dict(role='user',content='Hi')])
            self.assertEqual(result,'Done')
            req = op.return_value.open.call_args.args[0]
            self.assertEqual(req.full_url,p['url']+'/messages')
            self.assertEqual(req.get_header('X-api-key'),'abc')
            self.assertEqual(req.get_header('Anthropic-version'),'2023-06-01')
            body = json.loads(req.data)
            self.assertEqual(body['system'],'prompt')
            self.assertEqual(body['messages'],[dict(role='user',content='Hi')])

    @patch('providers.build_opener')
    def test_get_headers(self,op):
        op.return_value.open.return_value.__enter__.return_value.read.return_value = b'{}'
        for kind,header,expected in [('gemini','X-goog-api-key','test'),('openai','Authorization','Bearer test')]:
            pv.request('https://example.org',kind,'test')
            req = op.return_value.open.call_args.args[0]
            self.assertEqual(req.get_header(header),expected)
            self.assertEqual(req.get_method(),'GET')


class Decode(unittest.TestCase):
    """Compatible gateways differ in what they put in content."""

    def test_anthropic_string_and_missing_content_are_handled(self):
        self.assertEqual(toolkit.decode(dict(role='assistant',content='Plain answer.'),anthropic=True),
                         'Plain answer.')
        for content in (None,'',[]):
            with self.subTest(content=content):
                with self.assertRaises(ValueError) as caught:
                    toolkit.decode(dict(role='assistant',content=content),anthropic=True)
                self.assertIn('no text',str(caught.exception))

    def test_anthropic_blocks_tolerate_missing_fields(self):
        message = dict(role='assistant',content=[dict(type='text',text='Answer.'),dict(type='text'),
                                                 {'type':'tool_use','id':'1','name':'list','input':{'path':'.'}}])
        batch = toolkit.decode(message,anthropic=True)
        self.assertEqual(len(batch.tasks),1)
        self.assertEqual(batch.tasks[0],dict(action='list',path='.'))

    def test_openai_missing_tool_calls_is_text(self):
        self.assertEqual(toolkit.decode(dict(role='assistant',content='Hi'),anthropic=False),'Hi')
        with self.assertRaises(ValueError):
            toolkit.decode(dict(role='assistant',content=None),anthropic=False)

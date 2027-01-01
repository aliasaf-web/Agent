"""No provider credentials or live machine changes required."""
from email.message import Message
from io import BytesIO
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch
from urllib.error import HTTPError

import actions
import conversation
import edits
import engine
import providers
import toolkit
import webpage


def native(*tasks):
    calls = []
    for i,task in enumerate(tasks):
        name,args = task
        calls.append(dict(id='call'+str(i),type='function',
                          function=dict(name=name,arguments=json.dumps(args)),
                          extra_content={'google':{'thought_signature':'opaque'}}))
    return dict(role='assistant',content=None,tool_calls=calls)


def completion(message):
    if isinstance(message,str):
        message = dict(role='assistant',content=message)
    return json.dumps(dict(choices=[dict(message=message)])).encode()


class Workflow(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name).resolve()
        self.stop = threading.Event()
        self.approve = Mock(return_value=True)
        self.show = Mock()
        self.receipts = []
        self.catalogue = providers.Catalogue({})

    def launch(self,question,ask,**kwargs):
        return engine.run(ask,[dict(role='user',content=question)],self.root,self.approve,
                          self.show,self.stop,receipts=self.receipts,**kwargs)

    def session(self,kind='gemini',**kw):
        return providers.Session(self.catalogue.providers[kind],'test','key',engine.available(**kw))

    def test_scope_and_conversation(self):
        for phrase in ['Who are you really?', 'Music', 'Pictures', 'Write a story about a file', 'Is this a good idea?',
                       'What is the latest release of this library?', 'Explain electric current',
                       'What is the latest news about the election and why does it matter?',
                       'What is the weather in London?', 'Search for sources then write a report']:
            with self.subTest(phrase=phrase):
                self.assertIsNone(actions.direct(phrase,connected=True))
                ask = Mock(return_value='An answer.')
                self.assertEqual(self.launch(phrase,ask),'An answer.')
                prompt = ask.call_args.args[0][0]['content']
                self.assertIn('general-purpose',prompt)
                self.assertNotIn('Debian',prompt)
                self.assertNotIn('Chromium',prompt)
        self.approve.assert_not_called()

    def test_compatibility_paths(self):
        self.assertIsNone(actions.direct('latest news',connected=True))
        # No news shortcut exists, with or without a model: the model decides what to search.
        self.assertIsNone(actions.direct('latest news',connected=True,quick_web=True))
        self.assertEqual(actions.direct('/web example',connected=True)['action'],'search')
        self.assertEqual(actions.direct('show my downloads',connected=True)['action'],'list')
        # Installing is no longer a shortcut with its own path: the model decides.
        self.assertIsNone(actions.direct('install chromium',connected=True))
        self.assertIsNone(actions.direct('what version?',connected=True))

    @patch('engine.build_opener')
    def test_native_chain(self,op):
        req = op.return_value.open
        req.return_value.__enter__.return_value.read.side_effect = [
            completion(native(('mkdir',dict(path='work')))),
            completion(native(('create',dict(path='work/idea.md',content='Ideas')))),
            completion(native(('read',dict(path='work/idea.md')))),
            completion('Verified.')]
        self.assertEqual(self.launch('Create a folder, write notes there and check them.',self.session()),'Verified.')
        self.assertEqual((self.root/'work/idea.md').read_text(),'Ideas')
        self.assertEqual(self.approve.call_count,3)
        body = json.loads(req.call_args.args[0].data)
        self.assertIn('Model identifier',body['messages'][0]['content'])
        self.assertIn('create',[x['function']['name'] for x in body['tools']])
        self.assertNotIn('install',[x['function']['name'] for x in body['tools']])
        messages = body['messages']
        self.assertEqual(messages[-2]['tool_calls'][0]['extra_content']['google']['thought_signature'],'opaque')
        self.assertEqual(messages[-1]['role'],'tool')
        self.assertEqual(messages[-1]['tool_call_id'],'call0')
        self.assertEqual(json.loads(messages[-1]['content'])['output'],'Ideas')

    @patch('providers.request')
    def test_anthropic_batch(self,req):
        req.side_effect = [
            dict(content=[dict(type='text',text='Checking.'),
                          dict(type='tool_use',id='1',name='list',input=dict(path='.')),
                          dict(type='tool_use',id='2',name='info',input=dict(path='.'))]),
            dict(content=[dict(type='text',text='Done')])]
        self.assertEqual(self.launch('Check the folder',self.session('claude')),'Done')
        body = req.call_args.args[-1]
        self.assertIn('input_schema',body['tools'][0])
        self.assertEqual(body['messages'][-1]['role'],'user')
        blocks = body['messages'][-1]['content']
        self.assertEqual([b['tool_use_id'] for b in blocks],['1','2'])
        self.assertTrue(all(b['type']=='tool_result' and not b['is_error'] for b in blocks))
        self.assertEqual(self.approve.call_count,2)

    @patch('engine.build_opener')
    def test_fallback_keeps_review(self,op):
        read = op.return_value.open.return_value.__enter__.return_value.read
        read.side_effect = [HTTPError('https://example.org',400,'unsupported',{},BytesIO(b'tools unavailable')),
                            completion('{"action":"mkdir","path":"notes"}'),completion('Done.')]
        session = self.session('local')
        self.assertEqual(self.launch('Create a folder',session),'Done.')
        self.assertFalse(session.native)
        payload = json.loads(op.return_value.open.call_args.args[0].data)
        self.assertNotIn('tools',payload)
        self.assertIn('JSON object',payload['messages'][0]['content'])
        self.approve.assert_called_once()
        self.assertTrue((self.root/'notes').is_dir())

    @patch('providers.chat')
    def test_do_not_fallback_after_actions(self,ask):
        ask.side_effect=[toolkit.decode(native(('mkdir',dict(path='project')))),
                         HTTPError('https://example.org',400,'bad request',{},BytesIO(b'tool failure'))]
        with self.assertRaises(HTTPError):
            self.launch('Create folder project',self.session())
        self.approve.assert_called_once()
        self.assertEqual(ask.call_count,2)

    @patch('providers.chat',return_value='{"action":"mkdir","path":"demo"}')
    def test_json_example_is_text_in_native_mode(self,ask):
        result = self.launch('Show an example of JSON',self.session())
        self.assertIn('mkdir',result)
        self.approve.assert_not_called()

    def test_unsupported_native_calls(self):
        for obj in [native(('install',dict(package='foo'))),native(('propose_install',dict(package='foo'))),
                    native(('read',dict(path='notes',action='list'))),
                    native(('create',dict(path='a'))),native(('read',dict(path=123)))]:
            with self.assertRaises(toolkit.ToolError):
                toolkit.decode(obj)

    def test_batch_decline_stops_remaining_actions(self):
        ask = Mock(return_value=toolkit.decode(native(('list',dict(path='.')),('mkdir',dict(path='skip')))))
        self.approve.return_value = False
        self.launch('Check and organise',ask)
        self.assertFalse((self.root/'skip').exists())
        self.approve.assert_called_once()
        ask.assert_called_once()

    def test_disabled_tools(self):
        names = engine.available(False,False)
        self.assertNotIn('shell',names)
        self.assertNotIn('previous_result',names)
        self.launch('Hello',Mock(return_value=toolkit.decode(native(('shell',dict(command='false',write='false'))))),names=names)
        self.approve.assert_not_called()

    @patch('engine.search',return_value='A useful source\nhttps://example.org/a')
    @patch('webpage.read',return_value='Article body')
    def test_source_to_article_to_answer(self,read,search):
        replies = iter([toolkit.decode(native(('search',dict(query='Example source')))),
                        toolkit.decode(native(('page',dict(url='https://example.org/a')))),
                        'See [the article](https://example.org/a).'])
        answer = self.launch('Research the question',lambda m:next(replies))
        read.assert_called_once_with('https://example.org/a',self.stop)
        self.assertIn('https://example.org/a',answer)
        saved = conversation.remember([dict(role='user',content='Find sources')],answer,self.receipts)
        messages = conversation.messages(saved+[dict(role='user',content='Compare the first two')])
        self.assertIn('A useful source',messages[-2]['content'])
        self.assertNotIn('Article body',str(messages))

    def test_private_result_requires_consent(self):
        private = conversation.local_result([['You','show files'],['Local · folder','private-name']],1000)
        self.assertIn('private-name',private)
        self.approve.return_value = False
        def ask(messages):
            self.assertNotIn('private-name',str(messages))
            return toolkit.decode(native(('previous_result',{})))
        self.assertIsNone(self.launch('Which one is bigger?',ask,private=private))
        self.approve.assert_called_once_with(dict(action='context',preview=private))
        self.assertFalse(self.receipts)

    def test_share_after_review(self):
        def ask(messages):
            if messages[-1]['role']=='tool':
                self.assertIn('private-name',messages[-1]['content'])
                return 'There is one.'
            self.assertNotIn('private-name',str(messages))
            return toolkit.decode(native(('previous_result',{})))
        self.assertEqual(self.launch('Count them',ask,private='private-name'),'There is one.')
        history = conversation.remember([], 'There is one.',self.receipts)
        self.assertNotIn('private-name',str(history))

    def test_bounded_history(self):
        log=[]
        for i in range(25):
            log = conversation.remember(log+[dict(role='user',content=str(i))],'a'*1950,[])
        self.assertEqual(len(log),32)
        log[-1]['tool_calls'] = ['do not send']
        sent=conversation.messages(log+[dict(role='user',content='follow up')])
        self.assertEqual(sent[0]['role'],'user')
        self.assertEqual(sent[-1]['content'],'follow up')
        self.assertNotIn('tool_calls',str(sent))
        self.assertLessEqual(sum(len(x['content']) for x in sent),conversation.MAX_CHARS)

    def test_preview_and_apply(self):
        target = self.root/'note'
        target.write_bytes(b'alpha\r\nbeta\r\n')
        target.chmod(0o600)
        ask = Mock(side_effect=[toolkit.decode(native(('read',dict(path='note')))),
                        toolkit.decode(native(('edit',dict(path='note',old='alpha',new='gamma')))),'Done'])
        self.assertEqual(self.launch('Edit file note',ask),'Done')
        preview = self.approve.call_args.args[0]['preview']
        self.assertIn('-alpha',preview)
        self.assertIn('+gamma',preview)
        self.assertEqual(target.read_bytes(),b'gamma\r\nbeta\r\n')
        self.assertEqual(target.stat().st_mode & 0o777,0o600)

    def test_edit_cancel(self):
        target = self.root/'a'
        target.write_text('before')
        self.approve.side_effect = [True,False]
        self.launch('Update a file',Mock(side_effect=['{"action":"read","path":"a"}',
                     '{"action":"edit","path":"a","old":"before","new":"after"}']))
        self.assertEqual(target.read_text(),'before')

    def test_stale_preview(self):
        target = self.root/'a'
        target.write_text('before')
        plan = edits.prepare(self.root,dict(path='a',old='before',new='after'))
        target.write_text('someone else')
        with self.assertRaises(ValueError):
            plan.apply()
        self.assertEqual(target.read_text(),'someone else')
        self.assertEqual(list(self.root.iterdir()),[target])

    def test_edit_requires_unique_original(self):
        (self.root/'a').write_text('twice twice')
        (self.root/'link').symlink_to(self.root/'a')
        for path,old in [('a','twice'),('a','missing'),('link','twice twice')]:
            with self.assertRaises(ValueError):
                edits.prepare(self.root,dict(path=path,old=old,new='new'))

    def test_edit_requires_read(self):
        (self.root/'note').write_text('a')
        answer=self.launch('Edit file note',Mock(side_effect=[
            '{"action":"edit","path":"note","old":"a","new":"b"}','Done']))
        self.assertIn('Read the file',answer)
        self.approve.assert_not_called()

    @patch('webpage.PublicConnection')
    def test_page_text(self,conn):
        response = conn.return_value.getresponse.return_value
        response.status = 200
        response.headers = Message()
        response.headers['Content-Type']='text/html; charset=utf-8'
        response.read.return_value = b'<nav>Menu</nav><p>A &amp; B</p><script>hide</script><p>Example.</p>'
        self.assertEqual(webpage.read('https://example.org/story'),'https://example.org/story\nA & B\nExample.')
        response.status = 302
        with self.assertRaises(ValueError):
            webpage.read('https://example.org/story')

    def test_only_web_addresses_are_accepted(self):
        # Plain HTTP, other ports and a local address are all readable now; a
        # credential in the URL is not.
        for url in ('file:///tmp/data','https://user:pass@example.org','gopher://example.org'):
            with self.assertRaises(ValueError):
                webpage.address(url)
        self.assertEqual(webpage.address('http://example.org')[2:],('http',80))
        self.assertEqual(webpage.address('https://example.org:8443/x')[3],8443)
        # A public name that resolves into this network is still refused unless
        # the user confirmed that address itself.
        with patch('webpage.socket.getaddrinfo',return_value=[(None,('127.0.0.1',443))]), \
                patch('webpage.socket.create_connection') as connect:
            with self.assertRaises(ValueError):
                webpage.PublicConnection('example.org').connect()
            connect.assert_not_called()

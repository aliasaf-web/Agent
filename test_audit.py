"""Replays use disposable files and simulated services. No provider credentials needed."""
import json
from pathlib import Path
import tempfile
from threading import Event
from types import SimpleNamespace
import unittest
from unittest.mock import Mock,patch

import actions
import conversation
import engine
import files
import mcp
import permissions
import providers
import services
import storage
import toolkit


class Audit(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name).resolve()

    def invoke(self,answers,outputs):
        self.ask = Mock(side_effect=answers)
        with patch('engine.perform',side_effect=outputs) as self.op:
            return engine.run(self.ask,[dict(role='user',content='Please continue.')],self.root,
                              Mock(return_value=True),Mock(),Event(),names=list(toolkit.SPECS))

    def test_fresh_file_at_destination_survives(self):
        for op in ('copy','move'):
            src,dst = self.root/op,self.root/(op+'-target')
            src.write_text('original')
            plan = files.prepare(dict(action=op,path=src.name,to=dst.name),self.root)
            dst.write_text('other file')
            with self.assertRaises(FileExistsError):
                plan.apply()
            self.assertEqual(src.read_text(),'original')
            self.assertEqual(dst.read_text(),'other file')

    def test_changed_source_requires_new_review(self):
        for op in ('copy','move','trash'):
            src = self.root/op
            src.write_text('one')
            plan = files.prepare(dict(action=op,path=src.name,to='dest'),self.root)
            src.rename(self.root/(op+'-original'))
            src.write_text('two')
            with self.assertRaises(ValueError):
                plan.apply()
            self.assertEqual(src.read_text(),'two')
            self.assertFalse((self.root/'dest').exists())

    def test_no_topic_interception(self):
        policy = permissions.Policy('balanced',self.root,dict(confirm_changes=True))
        for prompt in ('news','install mpv','How can I remove them?',
                       'I have Thunar. How do I hide these launchers?', '¿Cómo puedo ocultarlos?'):
            self.assertIsNone(actions.direct(prompt,connected=True,quick_web=True))
            self.assertIsNone(actions.direct(prompt))
            self.assertTrue(policy.reason(dict(action='create',path='a',content=prompt),False,self.root))

    def test_failed_change_survives_unrelated_read(self):
        write = json.dumps(dict(action='shell',command='example',write='true'))
        read = json.dumps(dict(action='shell',command='uname',write='false'))
        result = self.invoke([write,read,'Done'],['Exit 1','Exit 0'])
        self.assertIn('shell failed',result)

    def test_failed_probe_does_not_replace_advice(self):
        read = json.dumps(dict(action='shell',command='inspect',write='false'))
        self.assertIn('Useful advice',self.invoke([read,'Useful advice'],['Exit 1']))

    def test_check_before_and_after(self):
        inspect = dict(action='shell',command='inspect',write='false')
        apply = dict(action='shell',command='apply',write='true')
        result = self.invoke([json.dumps(t) for t in (inspect,apply,dict(inspect,checks='2'))]+['Done'],
                             ['Exit 1','Exit 0','Exit 0'])
        self.assertEqual(result,'Done')
        self.assertEqual(self.op.call_count,3)

    def test_failed_source_then_explanation(self):
        task = dict(action='page',url='https://example.org')
        answer = self.invoke([json.dumps(task),'HTTP 404 explained'],[ValueError('404')])
        self.assertEqual(answer,'HTTP 404 explained')

    def test_repeated_native_search_can_recover(self):
        batch = toolkit.Batch({},['one'],[dict(action='search',query='example')],False)
        answer = self.invoke([batch,batch,'I can explain.'],[ValueError('Unavailable')]*2)
        self.assertEqual(answer,'I can explain.')

    def test_service_claim_requires_state(self):
        with patch.object(services,'backend',return_value='systemd'),patch.object(
                services,'run',side_effect=[(0,''),(3,'Active: inactive (dead)')]):
            with self.assertRaisesRegex(ValueError,'unverified'):
                services.control('demo','start')

    def test_hidden_context_and_large_lists(self):
        for n in range(302):
            (self.root/str(n)).touch()
        self.assertEqual(len(engine.perform(dict(action='list',path='.'),self.root,Event()).splitlines()),302)
        self.assertGreater(len(actions.find(self.root,'1',Event()).splitlines()),100)
        with patch.object(storage,'DATA',self.root):
            chats = storage.Chats()
            cards = [SimpleNamespace(kind='file',name=str(n),detail='Text') for n in range(13)]
            path = chats.update(None,[['You','Test']],[],'',items=cards)
            self.assertTrue(chats.flush())
            self.assertEqual(len(storage.Chats().records[path]['attachments']['0']),13)

    def test_private_context_and_resume(self):
        task = dict(action='mcp__test__run',tags=['a',{'b':True}],path='/external')
        history = conversation.remember([dict(role='user',content='Subject')],'Answer',
                    [(task,'hidden'*10000)],interrupted=True)
        self.assertTrue(conversation.repeat_change(history,task))
        self.assertFalse(conversation.repeat_change(history,dict(task,tags=['b'])))
        messages = conversation.messages(history+[dict(role='user',content='Next')])
        self.assertEqual(len(messages),3)
        self.assertNotIn('hidden',str(messages))
        with patch.object(engine,'perform',return_value='OK'):
            calls = [toolkit.Batch({},['a'],[task],False),'Yes']
            self.assertEqual(engine.run(Mock(side_effect=calls,native=True),[],self.root,Mock(return_value=True),
                                        Mock(),Event(),names=[task['action']]),'Yes')

    def test_external_preview_and_schema(self):
        task = dict(action='mcp__test__run',data='A'*5000+'END')
        self.assertIn('END',mcp.task_preview(task))
        with patch.object(mcp,'sessions',return_value={}),patch.object(mcp,'specs',return_value={
                task['action']:('Test',dict(properties={'n':{'type':'integer'}}))}):
            with self.assertRaises(ValueError):
                mcp.validate(task['action'],dict(n=2.4))

    def test_private_sources_require_review_before_web(self):
        for name in ('logs','service_status','mcp__demo__inspect'):
            policy = permissions.Policy('balanced',self.root,dict(shell=True))
            policy.reason(dict(action=name),False,self.root)
            self.assertTrue(policy.reason(dict(action='search',query='test'),False,self.root))

    def test_stop_and_feed(self):
        stop = Event()
        stop.set()
        with patch('engine.fetch') as fetch,self.assertRaises(ValueError):
            engine.perform(dict(action='search',query='x'),self.root,stop)
        fetch.assert_not_called()
        feed = '<rss><item><link>https://example.org</link><title>Guide</title></item></rss>'
        self.assertTrue(engine.items_from(feed,'auto'))

    def test_release_matches_readme(self):
        root = Path(__file__).parent
        name = 'aliasaf-agent_'+(root/'VERSION').read_text().strip()+'_all.deb'
        text = (root/'README.md').read_text()
        self.assertIn('sudo apt install ./'+name,text)
        self.assertIn('/raw/refs/heads/main/packages/'+name+')',text)
        self.assertTrue((root/'packages'/name).is_file())

    def test_unconfined_review_and_compound_elevation(self):
        policy = permissions.Policy('autonomous',self.root,dict(shell=True))
        with patch('sandbox.enabled',return_value=False):
            self.assertFalse(policy.automatic(dict(action='shell',command='example',write=True),False,self.root))
        with patch.object(engine,'elevate_prompt',return_value='pkexec'):
            with self.assertRaises(ValueError):
                engine.shell_command('sudo first && second',self.root)

    def test_shorthand_is_user_defined(self):
        self.assertIsNone(actions.direct('/web x',quick_web=True))
        tool = actions.direct('/s x',connected=True,quick_web=True,shortcuts=actions.aliases('s=search'))
        self.assertEqual(tool,dict(action='search',query='x'))
        self.assertIsNone(actions.direct('/s x',connected=True,quick_web=False,shortcuts=dict(s='search')))

    def test_unverified_outcome_stays_visible(self):
        question = 'Which version?'
        result = self.invoke([question],[])
        self.assertEqual(result,question)
        self.op.assert_not_called()

    def test_provider_continues_without_replaying_tools(self):
        result = self.invoke([json.dumps(dict(action='list',path='.')),toolkit.PartialText('part '),
                              toolkit.PartialText('two '),'three'],['example'])
        self.assertEqual(result,'part two three')
        self.op.assert_called_once()

    def test_provider_limit_cannot_trigger_incomplete_action(self):
        result = self.invoke([toolkit.PartialText('incomplete'),
                              toolkit.Batch({},['id'],[dict(action='mkdir',path='x')],False)],[])
        self.assertIsInstance(result,engine.Paused)
        self.op.assert_not_called()

    def test_old_external_receipts_do_not_transfer_raw_payloads(self):
        receipt = dict(action='mcp__server__list',result='private contents')
        history = [dict(role='user',content='Question'),
                   dict(role='assistant',content='Answer',evidence=json.dumps([receipt])),
                   dict(role='user',content='Continue')]
        outgoing = str(conversation.messages(history))
        self.assertIn(receipt['action'],outgoing)
        self.assertNotIn(receipt['result'],outgoing)

    def test_compatible_continuation_signals(self):
        with patch('engine.build_opener') as opener:
            response = opener.return_value.open.return_value.__enter__.return_value
            response.read.return_value = json.dumps(dict(choices=[dict(
                message=dict(content='one '),finish_reason='length')])).encode()
            self.assertIsInstance(engine.chat('https://example.org','abc','',[]),toolkit.PartialText)
        with patch('providers.request',return_value=dict(stop_reason='max_tokens',
                content=[dict(type='text',text='one ')])):
            provider = providers.spec('claude','')
            self.assertIsInstance(providers.chat(provider,'abc','',[]),toolkit.PartialText)

    def test_provider_cannot_truncate_tool_arguments(self):
        with patch('providers.request',return_value=dict(stop_reason='max_tokens',
                content=[dict(type='tool_use',name='mkdir')])):
            with self.assertRaises(toolkit.ToolError):
                providers.chat(providers.spec('claude',''),'abc','',[])

"""External MCP tools: discovery, validation, review and failure handling."""
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

import engine
import mcp
import permissions
import toolkit

HERE = str(Path(__file__).resolve().parent)
TOOLS = [dict(name='echo',description='Echo the text back.',
              inputSchema=dict(type='object',additionalProperties=False,
                               properties=dict(text=dict(type='string',description='Text')),
                               required=['text'])),
         dict(name='count',description='Count entries.',
              inputSchema=dict(type='object',properties=dict(n=dict(type='integer')),required=['n'])),
         dict(name='fail',description='Always fails.',inputSchema=dict(type='object',properties={})),
         dict(name='slow',description='Answers later.',inputSchema=dict(type='object',properties={})),
         dict(name='big',description='Returns a lot.',inputSchema=dict(type='object',properties={})),
         dict(name='bad__name',description='Unsafe.',inputSchema=dict(type='object',properties={})),
         dict(name='',description='Empty.',inputSchema=dict(type='object',properties={}))]


def serve():
    """A minimal stdio MCP server. Run as a subprocess by the tests."""
    for line in sys.stdin:
        try:
            message = json.loads(line)
        except ValueError:
            continue
        if not isinstance(message,dict):
            continue
        method = message.get('method')
        ident = message.get('id')
        reply = dict(result={})
        if method=='initialize':
            reply = dict(result=dict(protocolVersion='2024-11-05',capabilities=dict(tools={}),
                                     serverInfo=dict(name='fake',version='1')))
        elif method=='tools/list':
            reply = dict(result=dict(tools=TOOLS))
        elif method=='tools/call':
            params = message.get('params') or {}
            name = params.get('name')
            arguments = params.get('arguments') or {}
            if name=='echo':
                reply = dict(result=dict(content=[dict(type='text',text='echo: '+str(arguments.get('text','')))]))
            elif name=='count':
                reply = dict(result=dict(content=[dict(type='text',text='counted '+str(arguments.get('n')))]))
            elif name=='fail':
                reply = dict(result=dict(content=[dict(type='text',text='The tool failed.')],isError=True))
            elif name=='slow':
                time.sleep(5)
                reply = dict(result=dict(content=[dict(type='text',text='late')]))
            elif name=='big':
                reply = dict(result=dict(content=[dict(type='text',text='x'*(mcp.MAX_RESULT+50))]))
            else:
                reply = dict(error=dict(code=-32602,message='Unknown tool'))
        elif method is not None and ident is not None:
            reply = dict(error=dict(code=-32601,message='Unknown method'))
        if ident is not None:
            sys.stdout.write(json.dumps(dict(jsonrpc='2.0',id=ident,**reply))+'\n')
            sys.stdout.flush()


def command():
    script = 'import sys;sys.path.insert(0,%r);import test_mcp;test_mcp.serve()' % HERE
    return [sys.executable,'-c',script]


class External(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.stop = threading.Event()
        self.config = self.root/'mcp.json'
        self.write(dict(servers=dict(fake=dict(command=command()))))
        patcher = patch.dict(os.environ,{'AGENT_MCP_CONFIG':str(self.config)})
        patcher.start()
        self.addCleanup(patcher.stop)
        mcp.reset()
        self.addCleanup(mcp.reset)

    def write(self,data):
        self.config.write_text(json.dumps(data))

    def test_no_configuration_offers_nothing(self):
        self.config.unlink()
        mcp.reset()
        self.assertEqual(mcp.specs(),{})
        self.assertNotIn('mcp__fake__echo',engine.available())

    def test_tools_are_prefixed_advertised_and_offered(self):
        specs = mcp.specs()
        self.assertIn('mcp__fake__echo',specs)
        self.assertNotIn('mcp__fake__bad__name',specs)
        self.assertNotIn('mcp__fake__',specs)
        self.assertIn('mcp__fake__echo',engine.available())
        offered = toolkit.definitions(['mcp__fake__echo'],anthropic=True)
        schema = offered[0]['input_schema']
        self.assertEqual(schema['properties']['text']['type'],'string')
        self.assertEqual(schema['required'],['text'])
        self.assertIn('mcp__fake__echo',toolkit.text_protocol(['mcp__fake__echo']))
        self.assertEqual(toolkit.schema('read')[1]['properties']['path']['type'],'string')

    def test_call_round_trip(self):
        result = engine.perform(dict(action='mcp__fake__echo',text='hello'),self.root,self.stop)
        self.assertEqual(result,'echo: hello')
        again = engine.perform(dict(action='mcp__fake__count',n=3),self.root,self.stop)
        self.assertEqual(again,'counted 3')

    def test_a_tool_error_is_plain_text(self):
        with self.assertRaises(ValueError) as caught:
            engine.perform(dict(action='mcp__fake__fail'),self.root,self.stop)
        self.assertEqual(str(caught.exception),'The tool failed.')

    def test_every_external_tool_needs_review(self):
        policy = permissions.Policy('autonomous',self.root,{'shell':True})
        reason = policy.reason(dict(action='mcp__fake__echo',text='x'),False,self.root)
        self.assertIn('review',reason)
        self.assertEqual(permissions.risk('mcp__fake__echo'),'privileged')

    def test_arguments_are_validated(self):
        self.assertEqual(toolkit.validate(dict(action='mcp__fake__count',n=2)),
                         dict(action='mcp__fake__count',n=2))
        for bad in (dict(action='mcp__fake__echo'),
                    dict(action='mcp__fake__echo',text=5),
                    dict(action='mcp__fake__echo',text='x',other='y'),
                    dict(action='mcp__fake__count',n='2'),
                    dict(action='mcp__fake__count',n=True)):
            with self.subTest(bad=bad):
                with self.assertRaises(toolkit.ToolError):
                    toolkit.validate(bad)
        with self.assertRaises(toolkit.ToolError):
            toolkit.validate(dict(action='mcp__other__echo',text='x'))

    def test_disabled_and_broken_servers_are_skipped(self):
        self.write(dict(servers=dict(off=dict(command=command(),enabled=False),
                                     missing=dict(command=['/nonexistent/server']),
                                     fake=dict(command=command()))))
        mcp.reset()
        self.assertEqual(set(mcp.specs()),{'mcp__fake__echo','mcp__fake__count','mcp__fake__fail',
                                           'mcp__fake__slow','mcp__fake__big'})
        self.assertEqual(engine.perform(dict(action='mcp__fake__echo',text='ok'),self.root,self.stop),
                         'echo: ok')

    def test_stop_and_timeout_are_reported(self):
        stop = threading.Event()
        stop.set()
        with self.assertRaises(ValueError) as caught:
            engine.perform(dict(action='mcp__fake__slow'),self.root,stop)
        self.assertIn('stopped',str(caught.exception))
        with self.assertRaises(ValueError) as caught:
            mcp.call('mcp__fake__slow',{},timeout=0.2)
        self.assertIn('did not answer',str(caught.exception))

    def test_output_is_capped(self):
        result = engine.perform(dict(action='mcp__fake__big'),self.root,self.stop)
        self.assertEqual(len(result),mcp.MAX_RESULT)

    def test_titles_are_readable_in_the_transcript(self):
        self.assertEqual(engine.title('mcp__fake__echo'),'Fake · echo')
        self.assertEqual(engine.title('package_status'),'Package Status')
        self.assertIn('echo',mcp.task_preview(dict(action='mcp__fake__echo',text='x')))

    def test_a_broken_server_does_not_break_availability(self):
        self.config.write_text('{not json')
        mcp.reset()
        self.assertNotIn('mcp__fake__echo',engine.available())
        self.assertIn('read',engine.available())


if __name__ == '__main__':
    unittest.main()

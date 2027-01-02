"""Regression checks for interrupted work, local privacy and durable saves."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import Mock,patch

import attachments
import conversation
import edits
import engine
import permissions
import providers
import runtime
import storage


class Release(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        data = patch.object(storage,'DATA',self.root/'data')
        data.start()
        self.addCleanup(data.stop)
        self.stop = threading.Event()

    def test_version_works_without_display(self):
        output = subprocess.check_output([sys.executable,'-B','app.py','--version'],text=True)
        self.assertEqual(output.strip(),'Agent '+runtime.VERSION)
        self.assertEqual(runtime.USER_AGENT,'AliasafAgent/'+runtime.VERSION)

    def test_diagnostic_log_is_private_and_bounded(self):
        with patch.dict(os.environ,{'XDG_STATE_HOME':str(self.root)}),patch.object(runtime,'_enabled',True):
            runtime.event('read','automatic')
            runtime.event('password=secret','failed')
            runtime.event('create','/private/secret')
            log = runtime.log_path()
            self.assertEqual(log.stat().st_mode & 0o777,0o600)
            self.assertEqual(len(log.read_text().splitlines()),1)
            self.assertNotIn('secret',log.read_text())
            with patch.object(runtime,'MAX_LOG',1):
                for _ in range(3):
                    runtime.event('edit','denied')
            self.assertEqual(len(list(log.parent.iterdir())),2)
            self.assertIn('edit denied',log.read_text())
            log.unlink()
            other = self.root/'other'
            other.write_text('untouched')
            log.symlink_to(other)
            runtime.event('create','success')
            self.assertEqual(other.read_text(),'untouched')

    def test_private_paths_in_provider_results(self):
        for action in ('mkdir','create'):
            target = action+'-example'
            task = json.dumps(dict(action=action,path=target,**({'content':'Hi'} if action=='create' else {})))
            for first in (True,False):
                replies = iter([task,'OK'])
                requests = []
                def ask(messages):
                    requests.append(messages[-1]['content'])
                    return next(replies)
                engine.run(ask,[],self.root,lambda _:True,lambda *_:None,self.stop)
                result = requests[-1]
                self.assertNotIn(str(self.root),result)
                self.assertNotIn('Errno',result)
                self.assertIn('Created '+target if first else 'already exists',result)

    def test_friendly_errors(self):
        for exc in (IsADirectoryError(), PermissionError(), FileNotFoundError(), NotADirectoryError(),
                    UnicodeDecodeError('utf8',b'\xff',0,1,'broken'),OSError(28,'full','/private/document')):
            self.assertNotIn('/private',engine.failure(exc,self.root))
            self.assertNotIn('Errno',engine.failure(exc,self.root))
        self.assertEqual(engine.perform(dict(action='shell',command='pwd',write='false'),self.root,self.stop),'Exit 0\n.\n')

    def test_no_step_or_batch_limit(self):
        replies = iter([json.dumps(dict(action='mkdir',path=str(i))) for i in range(12)]+['Done'])
        result = engine.run(lambda _:next(replies),[],self.root,lambda _:True,lambda *_:None,self.stop)
        self.assertEqual(result,'Done')
        self.assertEqual(len(list(self.root.iterdir())),12)
        (self.root/'many').mkdir()
        calls = iter([json.dumps(dict(action='mkdir',path=f'many/{i}')) for i in range(50)]+['Enough'])
        result = engine.run(lambda _:next(calls),[],self.root,lambda _:True,lambda *_:None,self.stop)
        self.assertEqual(result,'Enough')
        # Fifty steps in one request, where the old ceiling was forty-eight.
        self.assertEqual(len(list((self.root/'many').iterdir())),50)

    def test_a_batch_of_any_size_runs_whole(self):
        response = engine.toolkit.Batch({},['a','b'],[dict(action='mkdir',path='a'),
                                      dict(action='mkdir',path='b')],False)
        approve = Mock(return_value=True)
        answer = engine.run(lambda _:response,[],self.root,approve,Mock(),self.stop)
        self.assertTrue((self.root/'a').is_dir() and (self.root/'b').is_dir())
        self.assertNotIn('Paused',answer)

    def test_history_checkpoints(self):
        task = dict(action='edit',path='draft.txt',old='original',new='revised')
        history = conversation.remember([dict(role='user',content='Work on draft.txt')],
                 'Interrupted',[(task,'private file body')],interrupted=True)
        sent = conversation.messages(history+[dict(role='user',content='continue')])
        self.assertIn('interrupted',sent[1]['content'])
        self.assertIn('draft.txt',sent[1]['content'])
        self.assertNotIn('private file body',str(sent))
        self.assertNotIn('original',str(sent))
        self.assertTrue(conversation.repeat_change(history,task))
        self.assertFalse(conversation.repeat_change(history,dict(task,path='second.txt')))
        self.assertFalse(conversation.repeat_change(history,dict(action='read',path='draft.txt')))

    def test_approval_reasons(self):
        policy = permissions.Policy('balanced',self.root,dict(local=False,shell=True))
        reason = lambda **args:policy.reason(args,False,self.root)
        self.assertFalse(reason(action='create',path='cookie-recipe.txt',content='Mix the flour.'))
        # No file name is suspicious any more: a cookie file is a file.
        self.assertFalse(reason(action='read',path='cookies.txt'))
        self.assertIn('local data',reason(action='search',query='photos'))
        self.assertIn('external content',reason(action='list',path='.'))
        # The name rule survives only for attachments, which are sent to a provider.
        for name in ('my-cookies.sqlite','cookie.json','.cookie','cookie-recipe.pem','secrets.txt'):
            self.assertTrue(permissions.sensitive_name(name))

    def test_terminal_stop_and_eof(self):
        self.stop.set()
        self.assertEqual(engine.shell('true',self.root,self.stop),'Command stopped.')
        self.stop.clear()
        self.assertEqual(engine.shell('exec 1>&- 2>&-; sleep 0.1',self.root,self.stop),'Exit 0\n')
        # There is no wall clock to hit: a slow command runs until it ends.
        self.assertEqual(engine.shell('sleep 1; printf late',self.root,self.stop),'Exit 0\nlate')

    def test_settings_sync_and_cleanup(self):
        cat = providers.Catalogue({})
        path = self.root/'prefs.json'
        cat.approval_mode = 'autonomous'
        cat.search_url = 'https://my.host/search?q={q}'
        with patch.object(os,'fsync',wraps=os.fsync) as sync:
            cat.save(path,self.root)
            self.assertGreaterEqual(sync.call_count,2)
        self.assertEqual(providers.Catalogue(json.loads(path.read_text())).approval_mode,'autonomous')
        self.assertEqual(providers.Catalogue(json.loads(path.read_text())).search_url,
                         'https://my.host/search?q={q}')
        self.assertEqual(providers.Catalogue(dict(approval_mode='nonsense')).approval_mode,'ask')
        old = path.read_bytes()
        with patch.object(os,'replace',side_effect=OSError('No space')):
            with self.assertRaises(OSError):
                cat.save(path,self.root)
        self.assertEqual(path.read_bytes(),old)
        self.assertEqual(list(self.root.iterdir()),[path])
        cat.preferences = object()
        with self.assertRaises(TypeError):
            cat.save(path,self.root)
        self.assertEqual(list(self.root.iterdir()),[path])

    def test_edit_checks_directory_and_syncs(self):
        path = self.root/'notes'
        path.write_text('first')
        task = dict(path='notes',old='first',new='next')
        with patch.object(os,'access',side_effect=lambda p,_:p!=self.root):
            with self.assertRaisesRegex(ValueError,'folder'):
                edits.prepare(self.root,task)
        with patch.object(os,'fsync',wraps=os.fsync) as sync:
            edits.prepare(self.root,task).apply()
            self.assertGreaterEqual(sync.call_count,2)

    def test_preview_survives_delete_failure(self):
        chats = storage.Chats()
        item = attachments.Item('photo.png','image',image=b'large',preview=b'small')
        path = chats.update(None,[['You','photo']],[],'',items=[item])
        key = chats.records[path]['attachments']['0'][0]['preview']
        self.assertTrue(chats.flush())
        with patch.object(Path,'unlink',side_effect=PermissionError):
            with self.assertRaises(PermissionError):
                chats.delete(path)
        self.assertEqual(storage.Chats().preview(path,key),b'small')

    def test_old_orphans_only(self):
        def preview(letter,old=True):
            directory = storage.DATA/'previews'/(letter*32+'.json')
            directory.mkdir(parents=True)
            f = directory/('e'*32+'.thumb')
            f.write_bytes(b'demo')
            if old:
                for path in (f,directory):
                    os.utime(path,(1,1))
            return f
        orphan = preview('a')
        recent = preview('b',False)
        damaged = preview('c')
        unknown = preview('z')
        target = storage.DATA/'chats'/damaged.parent.name
        target.parent.mkdir()
        target.write_text('invalid')
        storage.Chats()
        self.assertFalse(orphan.exists())
        self.assertTrue(all(f.exists() for f in (recent,damaged,unknown)))

    def test_changed_endpoint_stays_disabled(self):
        previous = 'https://old.example.org/v1'
        cat = providers.Catalogue(dict(providers={'gemini':dict(url=previous,stored=True,enabled=True)}))
        self.assertFalse(cat.providers['gemini']['stored'])
        self.assertFalse(cat.providers['gemini']['enabled'])
        self.assertEqual(cat.changed_endpoints.get('gemini'),previous)
        cat.save(self.root/'config',self.root)
        self.assertEqual(providers.Catalogue(json.loads((self.root/'config').read_text())).changed_endpoints,
                         cat.changed_endpoints)

    def test_missing_pillow(self):
        with patch.dict(sys.modules,{'PIL':None}):
            with self.assertRaisesRegex(ValueError,'python3-pil'):
                attachments.Item.pasted('sample.png',b'')


class VersionFile(unittest.TestCase):
    def test_a_missing_or_empty_version_file_does_not_stop_the_app(self):
        with tempfile.TemporaryDirectory() as folder:
            missing = Path(folder)/'VERSION'
            self.assertEqual(runtime.read_version(missing),runtime.UNKNOWN_VERSION)
            missing.write_text('\n')
            self.assertEqual(runtime.read_version(missing),runtime.UNKNOWN_VERSION)
            missing.write_text('9.9.9\n')
            self.assertEqual(runtime.read_version(missing),'9.9.9')
        self.assertNotEqual(runtime.VERSION,'')

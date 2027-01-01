"""Exercise new conversations, older snapshots, retries and local-only titles."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import storage


class ChatsTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = patch.object(storage,'DATA',Path(tmp.name))
        root.start()
        self.addCleanup(root.stop)
        self.chats = storage.Chats()
        self.log = [['You','Hi!'],['Agent','Hello.'],['You','Can you compare these two drafts?']]

    def save(self,path=None,log=None):
        path = self.chats.update(path, self.log if log is None else log, [],'')
        self.assertTrue(self.chats.flush())
        return path

    def test_no_empty_chat(self):
        self.assertIsNone(self.save(log=[]))
        self.assertFalse((storage.DATA/'chats').exists())

    def test_same_chat_and_duplicate_titles(self):
        path = self.save()
        second = self.save()
        self.assertNotEqual(path,second)
        self.assertEqual(storage.Chats().recent(),[second,path])
        log = self.log+[['Agent','The first draft is shorter.']]
        history = [dict(role='user',content='Compare'),dict(role='assistant',content='Here.')]
        self.chats.update(path,log,history,'local|http://localhost:11434/v1')
        self.assertTrue(self.chats.flush())
        restored = storage.Chats()
        self.assertEqual(restored.recent(),[path,second])
        self.assertEqual(restored.records[path]['log'],log)
        self.assertEqual(restored.records[path]['history'],history)
        self.assertEqual(restored.records[second]['log'],self.log)
        self.assertEqual(restored.records[path]['provider'],'local|http://localhost:11434/v1')
        self.assertEqual(path.stat().st_mode & 0o777,0o600)
        self.assertEqual(path.parent.stat().st_mode & 0o777,0o700)
        self.assertNotIn('policy',restored.records[path])

    def test_existing_snapshots(self):
        old = dict(log=self.log,history=[],provider='old')
        path = storage.save('chats',old)
        initial = path.read_bytes()
        self.chats = storage.Chats()
        self.assertEqual(path.read_bytes(),initial)
        self.assertEqual(self.chats.recent(),[path])
        self.assertEqual(self.save(path,self.log+[['Agent','More']]),path)
        self.assertEqual(len(list(path.parent.glob('*.json'))),1)

    def test_title_generation(self):
        self.assertEqual(storage.auto_title(self.log),'Compare these two drafts?')
        self.assertEqual(storage.auto_title(self.log[:2]),'Hi!')
        self.assertEqual(storage.auto_title([['You','  Read\n   this.  ']]),'Read this.')
        self.assertEqual(storage.auto_title([['You','你好 世界']]),'你好 世界')
        self.assertLessEqual(len(storage.auto_title([['You','long '*50]])),64)

    def test_manual_title_persists(self):
        first = self.save()
        second = self.save()
        self.chats.rename(first,'   Trip\nnotes   ')
        self.assertTrue(self.chats.flush())
        restored = storage.Chats()
        self.assertEqual(restored.recent(),[second,first])
        self.chats = restored
        self.save(first,self.log+[['You','A new message']])
        self.assertEqual(storage.title(storage.Chats().records[first]),'Trip notes')
        for name in ['   ','x'*101]:
            with self.assertRaises(ValueError):
                self.chats.rename(first,name)

    def test_failed_write_and_retry(self):
        path = self.save()
        old = path.read_bytes()
        new_log = self.log+[['Agent','New answer']]
        with patch.object(storage.os,'replace',side_effect=OSError('disk full')):
            self.chats.update(path,new_log,[],'')
            self.assertFalse(self.chats.flush())
            self.assertEqual(path.read_bytes(),old)
            self.assertEqual(list(path.parent.iterdir()),[path])
            self.assertEqual(self.chats.records[path]['log'],new_log)
        self.assertTrue(self.chats.flush())
        self.assertEqual(storage.Chats().records[path]['log'],new_log)

    def test_delete_and_no_recreation(self):
        first = self.save()
        second = self.save()
        self.chats.rename(first,'Pending')
        self.chats.delete(first)
        self.assertTrue(self.chats.flush())
        self.assertFalse(first.exists())
        self.assertEqual(storage.Chats().recent(),[second])
        with self.assertRaises(KeyError):
            self.chats.delete(storage.DATA/'other')

    def test_unwritable_deletion_retains_entry(self):
        path = self.save()
        with patch.object(Path,'unlink',side_effect=PermissionError):
            with self.assertRaises(PermissionError):
                self.chats.delete(path)
        self.assertIn(path,self.chats.records)
        self.assertTrue(path.exists())

    def test_bad_chat_files_are_skipped(self):
        path = self.save()
        for i,data in enumerate([{},[],dict(log=[['You']]),dict(log=[[1,2]]),
                                 dict(log=self.log,history=['invalid'])]):
            (path.parent/f'{i}.json').write_text(json.dumps(data))
        (path.parent/'bad.json').write_text('{')
        (path.parent/'link.json').symlink_to(path)
        self.assertEqual(storage.Chats().recent(),[path])

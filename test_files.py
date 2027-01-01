"""Move, copy and recycle: checked plans, honest refusals, real results."""
import json
import os
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch

import engine
import files
import permissions


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.data = self.root/'data'
        env = patch.dict(os.environ,{'XDG_DATA_HOME':str(self.data)})
        env.start()
        self.addCleanup(env.stop)
        self.work = self.root/'work'
        self.work.mkdir()
        self.doc = self.work/'Report.pdf'
        self.doc.write_text('one')
        self.stop = threading.Event()

    def prepare(self,**task):
        return files.prepare(task,self.work)


class Prepare(Base):
    def test_move_plan_shows_both_paths_and_nothing_changes(self):
        plan = self.prepare(action='move',path='Report.pdf',to='Moved.pdf')
        self.assertIn('Report.pdf',plan.preview())
        self.assertIn('Moved.pdf',plan.preview())
        self.assertIn('Move to',plan.preview())
        self.assertTrue(self.doc.exists())
        self.assertEqual(plan.apply(),'Moved Report.pdf to the workspace root')
        self.assertEqual((self.work/'Moved.pdf').read_text(),'one')
        self.assertFalse(self.doc.exists())

    def test_copy_keeps_the_original(self):
        plan = self.prepare(action='copy',path='Report.pdf',to='Copy.pdf')
        self.assertIn('The original stays',plan.preview())
        self.assertEqual(plan.apply(),'Copied Report.pdf to the workspace root')
        self.assertEqual(self.doc.read_text(),'one')
        self.assertEqual((self.work/'Copy.pdf').read_text(),'one')

    def test_a_folder_copies_with_its_contents(self):
        tree = self.work/'Tree'
        (tree/'deeper').mkdir(parents=True)
        (tree/'deeper'/'note.txt').write_text('text')
        plan = self.prepare(action='copy',path='Tree',to='Tree copy')
        self.assertIn('2 items',plan.preview())
        plan.apply()
        self.assertEqual((self.work/'Tree copy'/'deeper'/'note.txt').read_text(),'text')
        self.assertEqual((tree/'deeper'/'note.txt').read_text(),'text')

    def test_refusals_are_plain_sentences(self):
        (self.work/'Taken.pdf').write_text('busy')
        (self.work/'link').symlink_to(self.doc)
        cases = [
            (dict(action='move',path='Report.pdf',to='Taken.pdf'),'already exists'),
            (dict(action='move',path='Report.pdf',to='../outside.pdf'),'relative path'),
            (dict(action='move',path='/etc/passwd',to='x'),'relative path'),
            (dict(action='move',path='.',to='x'),'not the workspace itself'),
            (dict(action='move',path='link',to='x'),'not a link'),
            (dict(action='move',path='missing.pdf',to='x'),'not in the workspace'),
            (dict(action='copy',path='Report.pdf',to='NoFolder/Copy.pdf'),'does not exist'),
            (dict(action='trash',path='.hidden'),'hidden'),
        ]
        (self.work/'.hidden').write_text('secret')
        for task,expected in cases:
            with self.assertRaises(ValueError) as caught:
                files.prepare(task,self.work)
            self.assertIn(expected,str(caught.exception),task)
        self.assertTrue(self.doc.exists())

    def test_a_folder_cannot_enter_itself(self):
        (self.work/'Tree'/'inner').mkdir(parents=True)
        with self.assertRaises(ValueError) as caught:
            self.prepare(action='move',path='Tree',to='Tree/inner')
        self.assertIn('inside itself',str(caught.exception))

    def test_the_same_path_is_refused(self):
        with self.assertRaises(ValueError) as caught:
            self.prepare(action='copy',path='Report.pdf',to='Report.pdf')
        self.assertIn('same',str(caught.exception))

    def test_oversized_folders_are_refused(self):
        tree = self.work/'Tree'
        tree.mkdir()
        for number in range(4):
            (tree/f'{number}.txt').write_text('x')
        with patch.object(files,'MAX_ITEMS',2):
            with self.assertRaises(ValueError) as caught:
                self.prepare(action='copy',path='Tree',to='Copy')
        self.assertIn('too large',str(caught.exception))
        self.assertFalse((self.work/'Copy').exists())


class Recycle(Base):
    def test_trash_records_where_it_came_from(self):
        plan = self.prepare(action='trash',path='Report.pdf')
        self.assertIn('wastebasket',plan.preview())
        self.assertEqual(plan.apply(),'Moved Report.pdf to the wastebasket')
        files_dir = self.data/'Trash'/'files'
        info = self.data/'Trash'/'info'/'Report.pdf.trashinfo'
        self.assertTrue((files_dir/'Report.pdf').exists())
        record = info.read_text()
        self.assertIn('[Trash Info]',record)
        self.assertIn('Path='+str(self.doc),record)
        self.assertRegex(record,r'DeletionDate=\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d')
        self.assertFalse(self.doc.exists())

    def test_a_second_copy_gets_its_own_name(self):
        self.prepare(action='trash',path='Report.pdf').apply()
        self.doc.write_text('again')
        self.prepare(action='trash',path='Report.pdf').apply()
        names = sorted(p.name for p in (self.data/'Trash'/'files').iterdir())
        self.assertEqual(names,['Report.pdf','Report.pdf.2'])
        self.assertTrue((self.data/'Trash'/'info'/'Report.pdf.2.trashinfo').exists())

    def test_an_item_inside_the_wastebasket_is_left_alone(self):
        with patch.dict(os.environ,{'XDG_DATA_HOME':str(self.work/'data')}):
            self.prepare(action='trash',path='Report.pdf').apply()
            with self.assertRaises(ValueError) as caught:
                files.prepare(dict(action='trash',path='data/Trash/files/Report.pdf'),self.work)
        self.assertIn('already in the wastebasket',str(caught.exception))

    def test_a_failed_record_leaves_the_file_alone(self):
        with patch.object(files.os,'rename',side_effect=OSError(5,'io')):
            with self.assertRaises(OSError):
                self.prepare(action='trash',path='Report.pdf').apply()
        self.assertTrue(self.doc.exists())
        self.assertFalse((self.data/'Trash'/'info'/'Report.pdf.trashinfo').exists())


class Policy(Base):
    def reason(self,mode,**task):
        policy = permissions.Policy(mode,self.work,{'shell':True,'local':False,'web':False})
        return policy.reason(dict(action=task.pop('action'),**task),False,self.work)

    def test_balanced_reviews_moves_but_allows_copies(self):
        self.assertIn('moving',self.reason('balanced',action='move',path='Report.pdf',to='B.pdf'))
        self.assertEqual(self.reason('balanced',action='copy',path='Report.pdf',to='B.pdf'),'')
        self.assertEqual(self.reason('autonomous',action='move',path='Report.pdf',to='B.pdf'),'')

    def test_recycling_always_needs_review(self):
        for mode in permissions.MODES:
            self.assertTrue(self.reason(mode,action='trash',path='Report.pdf'))

    def test_sensitive_or_outside_paths_are_refused(self):
        for task in (dict(action='copy',path='.env',to='x'),
                     dict(action='copy',path='Report.pdf',to='.ssh/key'),
                     dict(action='copy',path='../Report.pdf',to='x')):
            self.assertTrue(self.reason('autonomous',**task),task)

    def test_advice_raises_the_bar_for_copies(self):
        policy = permissions.Policy('autonomous',self.work,{'shell':True},advice=True)
        self.assertEqual(policy.reason(dict(action='copy',path='Report.pdf',to='B.pdf'),False,
                                       self.work),permissions.ADVICE_REASON)


class Integration(Base):
    def test_the_model_can_move_a_file(self):
        replies = iter([json.dumps(dict(action='move',path='Report.pdf',to='Final.pdf')),'Done.'])
        seen = []
        def ask(messages):
            seen.append(messages)
            return next(replies)
        show = lambda title,text: None
        answer = engine.run(ask,[dict(role='user',content='move Report.pdf to Final.pdf')],
                            self.work,lambda task:True,show,self.stop)
        self.assertEqual(answer,'Done.')
        self.assertTrue((self.work/'Final.pdf').exists())
        self.assertFalse(self.doc.exists())

    def test_a_recycled_item_reports_the_wastebasket(self):
        shown = []
        replies = iter([json.dumps(dict(action='trash',path='Report.pdf')),'Recycled.'])
        answer = engine.run(lambda messages: next(replies),
                            [dict(role='user',content='delete Report.pdf')],
                            self.work,lambda task:True,lambda title,text: shown.append(title),
                            self.stop)
        self.assertEqual(answer,'Recycled.')
        self.assertIn('Wastebasket',shown)
        self.assertTrue((self.data/'Trash'/'files'/'Report.pdf').exists())

    def test_an_unapproved_move_changes_nothing(self):
        replies = iter([json.dumps(dict(action='move',path='Report.pdf',to='Final.pdf'))])
        answer = engine.run(lambda messages: next(replies),
                            [dict(role='user',content='move Report.pdf to Final.pdf')],
                            self.work,lambda task:False,lambda *a: None,self.stop)
        self.assertIsNone(answer)
        self.assertTrue(self.doc.exists())


if __name__=='__main__':
    unittest.main()

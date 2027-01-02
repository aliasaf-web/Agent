"""Message attachments, per-chat workspaces and provider wire formats."""
import base64
from io import BytesIO
import json
from pathlib import Path
import shutil
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch
from zipfile import ZipFile

import attachments as att
import conversation
import engine
import providers
import storage
import toolkit


def png():
    from PIL import Image
    buf = BytesIO()
    Image.new('RGB',(12,9),'blue').save(buf,'PNG')
    return buf.getvalue()


def pdf():
    # A tiny, self-contained text page.
    stream = b'BT /F1 15 Tf 24 70 Td (Test document) Tj ET\n'
    objects = [b'<< /Type /Catalog /Pages 2 0 R >>',
               b'<< /Type /Pages /Kids [3 0 R] /Count 1 >>',
               b'<< /Type /Page /Parent 2 0 R /MediaBox [0 0 300 130] '
               b'/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>',
               b'<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>',
               b'<< /Length %d >>\nstream\n'%len(stream)+stream+b'endstream']
    data = b'%PDF-1.4\n'
    table = b'xref\n0 6\n0000000000 65535 f \n'
    for index,body in enumerate(objects,1):
        table += b'%010d 00000 n \n'%len(data)
        data += b'%d 0 obj\n'%index+body+b'\nendobj\n'
    return data+table+b'trailer\n<< /Root 1 0 R /Size 6 >>\nstartxref\n%d\n'%len(data)+b'%%EOF\n'


class AttachmentTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.folder = self.root/'Research'
        self.folder.mkdir()
        self.file = self.folder/'notes.txt'
        self.file.write_text('Private content')
        self.request = dict(action='attached',folder_id='1',relative='notes.txt')

    def test_documents_and_code(self):
        for name,data in [('draft.py',b'print("hi")'), ('test.txt','café'.encode('utf-16'))]:
            self.assertEqual(att.document(name,data),'café' if name.endswith('.txt') else 'print("hi")')
        for ext,part in att.OFFICE.items():
            buf = BytesIO()
            with ZipFile(buf,'w') as z:
                z.writestr(part,'<x:p xmlns:x="urn:test"><x:t>hello</x:t></x:p>')
            self.assertEqual(att.document('letter'+ext,buf.getvalue()),'hello')
        for name,data in [('a.odt',b'fake'),('a.docx',b''),('x',b'\0data'),('x',b'\xff'),('a',b'   ')]:
            with self.assertRaises(ValueError):
                att.document(name,data)

    @unittest.skipUnless(shutil.which('pdftotext'),'needs poppler-utils')
    def test_pdf(self):
        self.assertEqual(att.document('note.PDF',pdf()).strip(),'Test document')
        with self.assertRaises(ValueError):
            att.document('broken.pdf',b'broken')

    def test_file_replacement(self):
        item = att.Item.local(self.file)
        self.file.unlink()
        self.file.write_text('changed')
        with self.assertRaisesRegex(ValueError,'changed'):
            att.Bundle([item])
        self.file.unlink()
        self.file.symlink_to(self.root)
        with self.assertRaises(ValueError):
            att.Item.local(self.file)
        with self.assertRaises(ValueError):
            att.Bundle([item])

    def test_no_item_text_or_size_ceiling(self):
        # Twenty items, a quarter of a million characters and a 20 MB file all
        # travel whole: the size the provider accepts is the provider's answer.
        self.assertEqual(len(att.Bundle([att.Item.local(self.file)]*20).inputs),20)
        self.file.write_text('a'*250_000)
        bundle = att.Bundle([att.Item.local(self.file)]*2)
        self.assertEqual(sum(len(e['text']) for e in bundle.inputs),500_000)
        with self.file.open('wb') as f:
            f.truncate(20*att.MB)
        self.assertEqual(att.Item.local(self.file).stamp[2],20*att.MB)

    def test_no_paths_or_accidental_folder_contents(self):
        bundle = att.Bundle([att.Item.local(self.folder)])
        content = bundle.content('Check it')
        self.assertIn('Research',content)
        self.assertNotIn('notes.txt',content)
        self.assertNotIn('Private content',content)
        self.assertNotIn(str(self.root),content)
        self.assertNotIn('attached',engine.available())
        self.assertIn('attached',engine.available(folders=True))
        toolkit.validate(self.request)

    def test_folder_boundaries(self):
        bundle = att.Bundle([att.Item.local(self.folder)])
        outside = self.root/'secret'
        outside.write_text('hidden')
        (self.folder/'link').symlink_to(outside)
        (self.folder/'up').symlink_to(self.root)
        (self.folder/'.env').write_text('hidden')
        sub = self.folder/'sub'
        sub.mkdir()
        (sub/'child').write_text('child')
        listing = json.loads(bundle.inspect(dict(self.request,relative='.')))
        self.assertEqual(listing['entries'],['notes.txt','sub/'])
        self.assertEqual(bundle.inspect(dict(self.request,relative='sub/child')),'child')
        for relative in ('../secret',str(outside),'link','up/secret','.env','sub/../notes.txt'):
            with self.assertRaises(ValueError):
                bundle.inspect(dict(self.request,relative=relative))
        with self.assertRaises(ValueError):
            bundle.inspect(dict(self.request,folder_id='2'))
        self.folder.rename(self.root/'old')
        self.folder.mkdir()
        with self.assertRaisesRegex(ValueError,'changed'):
            bundle.inspect(dict(self.request,relative='.'))

    def test_folder_review_and_ephemeral_results(self):
        bundle = att.Bundle([att.Item.local(self.folder)])
        history = [dict(role='user',content='Read this file')]
        for allow in (False,True):
            seen,receipts = [],[]
            def ask(messages):
                seen.append(json.dumps(messages))
                return json.dumps(self.request) if len(seen)==1 else 'Done.'
            approve = Mock(return_value=allow)
            show = Mock()
            with patch.object(bundle,'inspect',wraps=bundle.inspect) as read:
                answer = engine.run(ask,history,self.root,approve,show,threading.Event(),
                                    bundle=bundle,receipts=receipts)
                self.assertEqual(read.call_count,int(allow))
            self.assertEqual(approve.call_args.args[0]['preview'],str(self.file))
            self.assertNotIn('Private content',seen[0])
            self.assertNotIn('Private content',str(show.call_args_list))
            if allow:
                self.assertEqual(answer,'Done.')
                self.assertIn('Private content',seen[1])
                saved = conversation.remember(history,answer,receipts)
                self.assertNotIn('Private content',json.dumps(saved))
            else:
                self.assertIsNone(answer)
                self.assertEqual(len(seen),1)

    def test_file_is_inline_for_one_turn(self):
        bundle = att.Bundle([att.Item.local(self.file)])
        history = [dict(role='user',content='Read the file')]
        ask = Mock(return_value='Done.')
        approve = Mock()
        engine.run(ask,history,self.root,approve,Mock(),threading.Event(),bundle=bundle)
        approve.assert_not_called()
        ask.assert_called_once()
        sent = ask.call_args.args[0][-1]['content']
        self.assertIn('Private content',sent)
        self.assertNotIn('Private content',json.dumps(history))
        self.assertNotIn(str(self.root),sent)

    def test_provider_image_payloads(self):
        item = att.Item('screen.png','image',mime='image/png',image=b'pixels')
        bundle = att.Bundle([item,att.Item.local(self.file)])
        for kind in providers.PRESETS:
            session = providers.Session(dict(kind=kind),'test','',engine.available())
            history = [dict(role='user',content='Explain this')]
            with patch.object(providers,'chat',return_value='Description') as chat:
                engine.run(session,history,self.root,Mock(),Mock(),threading.Event(),bundle=bundle)
            parts = chat.call_args.args[3][-1]['content']
            self.assertIn('Private content',parts[0]['text'])
            block = parts[1]
            if kind in providers.ANTHROPIC:
                self.assertEqual(block['source']['media_type'],'image/png')
                data = block['source']['data']
            else:
                data = block['image_url']['url'].split(',')[1]
            self.assertEqual(base64.b64decode(data),b'pixels')
            self.assertEqual(history[-1]['content'],'Explain this')

    def test_image_preview_and_validation(self):
        try:
            data = png()
        except ImportError:
            self.skipTest('needs python3-pil')
        item = att.Item.pasted('Clipboard.png',data)
        self.assertTrue(item.preview)
        self.assertEqual(item.mime,'image/png')
        with self.assertRaises(ValueError):
            att.Item.pasted('Broken.png',b'not an image')
        path = self.root/'Screenshot.PNG'
        path.write_bytes(data)
        self.assertEqual(att.Item.local(path).image,item.image)

    def test_each_chat_keeps_workspace_through_rename(self):
        with patch.object(storage,'DATA',self.root):
            chats = storage.Chats()
            log = [['You','Hello']]
            a = chats.update(None,log,[],'',self.root)
            b = chats.update(None,log,[],'',self.folder)
            legacy = chats.update(None,log,[],'')
            chats.rename(a,'First')
            chats.update(a,log,[],'')
            self.assertTrue(chats.flush())
            reopened = storage.Chats().records
            self.assertEqual(reopened[a]['workspace'],str(self.root))
            self.assertEqual(reopened[b]['workspace'],str(self.folder))
            self.assertEqual(storage.title(reopened[a]),'First')
            self.assertNotIn('workspace',reopened[legacy])

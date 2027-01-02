"""Request policy, sensitive data checks and display-only attachment history."""
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch

from attachments import Item, Bundle
import engine
import permissions as pm
import providers
import storage


class PermissionTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.config = dict(shell=True,local=False,web=False)
        self.note = self.root/'note.txt'
        self.note.write_text('ordinary text')

    def confined(self,works):
        """Pretend this computer can (or cannot) run a command where nothing is writable."""
        return patch.multiple(pm.sandbox,enabled=Mock(return_value=works),
                              readonly=Mock(return_value=works))

    def allow(self,mode,action,**fields):
        return pm.Policy(mode,self.root,self.config).automatic(dict(action=action,**fields),False,self.root)

    def test_persistence(self):
        self.assertEqual(providers.Catalogue({}).approval_mode,'balanced')
        self.assertEqual(providers.Catalogue(dict(approval_mode='unknown')).approval_mode,'ask')
        for mode in pm.MODES:
            cat = providers.Catalogue({})
            cat.approval_mode = mode
            cat.save(self.root/'settings.json',self.root)
            saved = json.loads((self.root/'settings.json').read_text())
            self.assertEqual(providers.Catalogue(saved).approval_mode,mode)

    def test_modes(self):
        for mode in pm.MODES:
            common = mode!='ask'
            for action in ('list','read','find','info','create','mkdir'):
                self.assertEqual(self.allow(mode,action,path='note.txt'),common)
            for action in ('search',):
                self.assertEqual(self.allow(mode,action,query='top stories'),common)
            self.assertEqual(self.allow(mode,'page',url='https://example.org/latest'),common)
            self.assertEqual(self.allow(mode,'attached',preview=str(self.note)),common)
            self.assertEqual(self.allow(mode,'edit',path='note.txt',new='Hello'),mode=='autonomous')
            with self.confined(True):
                self.assertEqual(self.allow(mode,'shell',command='ls',write='false'),common)
                self.assertEqual(self.allow(mode,'shell',command='rm a',write='true'),
                                 mode=='autonomous')
            for action in ('install','delete','context','sensitive','other'):
                self.assertFalse(self.allow(mode,action))

    def test_sensitive_paths(self):
        (self.root/'link').symlink_to(self.note)
        for target in ('../outside','/etc/passwd','link'):
            for mode in pm.MODES:
                self.assertFalse(self.allow(mode,'read',path=target),target)
                self.assertFalse(self.allow(mode,'create',path=target),target)
        # Automatic access to potentially private names requires review.
        (self.root/'team'/'.ssh').mkdir(parents=True)
        for target in ('.env','team/.ssh/id_rsa','credentials.json','api-key.txt','.gitignore'):
            (self.root/target).parent.mkdir(parents=True,exist_ok=True)
            (self.root/target).write_text('x')
            for mode in ('balanced','autonomous'):
                self.assertFalse(self.allow(mode,'read',path=target),target)
        self.assertFalse(self.allow('autonomous','edit',path='note.txt',new=''))
        self.assertFalse(self.allow('autonomous','create',path='file.desktop'))
        # An attached file you handed over is readable; its name is not a verdict.
        self.assertTrue(self.allow('autonomous','attached',preview=str(self.root/'credentials.json')))

    def test_scope(self):
        policy = pm.Policy('balanced',self.root,self.config)
        self.assertFalse(policy.automatic(dict(action='list',path='.'),True,self.root.parent))
        self.assertFalse(policy.automatic(dict(action='read',path='note.txt'),False,self.root.parent))
        self.assertFalse(policy.automatic(dict(action='search',query='find user@example.org'),False,self.root))
        policy = pm.Policy('balanced',self.root,self.config)
        self.assertTrue(policy.automatic(dict(action='search',query='photos'),False,self.root))
        self.assertFalse(policy.automatic(dict(action='read',path='note.txt'),False,self.root))
        self.assertFalse(self.allow('balanced','search',query='find user@example.org'))
        self.assertFalse(self.allow('balanced','page',url='https://example.org/?token=abc1234'))

    def test_only_a_change_needs_review(self):
        """A command that cannot write needs no approval, whatever it is called."""
        reads = ('ls','ls -lh','whoami','uname -a','cat notes','apt list --installed',
                 'journalctl -n 20','flatpak list','pakku -Q','abc-unknown-tool --help')
        for command in reads:
            with self.confined(True):
                self.assertTrue(self.allow('balanced','shell',command=command,write='false'),command)
                self.assertTrue(self.allow('autonomous','shell',command=command,write='false'),command)
                self.assertFalse(self.allow('ask','shell',command=command,write='false'),command)
        for command in ('rm notes','python3 app.py','apt install anything','sh -c pwd',
                        'ls >a','echo x | sh','tar xf a.tar'):
            with self.confined(True):
                self.assertFalse(self.allow('balanced','shell',command=command,write='true'),command)
                self.assertTrue(self.allow('autonomous','shell',command=command,write='true'),command)

    def test_what_was_not_called_a_read_is_a_change(self):
        with self.confined(True):
            for mode in ('balanced','autonomous'):
                self.assertEqual(self.allow(mode,'shell',command='ls'),
                                 mode=='autonomous')

    def test_a_read_that_cannot_be_confined_still_asks(self):
        with self.confined(False):
            for mode in pm.MODES:
                self.assertFalse(self.allow(mode,'shell',command='ls',write='false'))
            self.assertFalse(self.allow('autonomous','shell',command='rm a',write='true'))

    def test_root_always_asks(self):
        for mode in pm.MODES:
            for command in ('sudo apt install mpv','pkexec dnf install mpv','doas apk add mpv'):
                self.assertFalse(self.allow(mode,'shell',command=command,write='true'),command)

    def test_the_shell_switch_still_turns_changes_off(self):
        self.config['shell'] = False
        with self.confined(True):
            self.assertFalse(self.allow('autonomous','shell',command='rm a',write='true'))
            self.assertTrue(self.allow('autonomous','shell',command='ls',write='false'))

    def test_hidden_entries_in_automatic_results(self):
        (self.root/'.ssh').mkdir()
        (self.root/'.ssh'/'hidden.txt').touch()
        (self.root/'credentials.txt').touch()
        for action in ('list','find'):
            task = dict(action=action,path='.',query='.txt')
            result = engine.perform(task,self.root,threading.Event(),automatic=True)
            self.assertEqual(result,'note.txt')

    def test_sensitive_output_never_reaches_provider_after_denial(self):
        secret = 'password=example-confidential'
        self.note.write_text(secret)
        ask = Mock(return_value=json.dumps(dict(action='read',path='note.txt')))
        show = Mock()
        consent = Mock(side_effect=[pm.AUTO,False])
        receipts = []
        result = engine.run(ask,[],self.root,consent,show,threading.Event(),receipts=receipts)
        self.assertIsNone(result)
        self.assertEqual(consent.call_args.args[0]['action'],'sensitive')
        self.assertNotIn(secret,str(show.call_args_list))
        self.assertNotIn(secret,str(ask.call_args_list))
        ask.assert_called_once()
        self.assertFalse(receipts)

    def test_selected_attachments(self):
        self.assertFalse(pm.sensitive_inputs(Bundle([Item.local(self.note)])))
        self.note.write_text('API_KEY="do-not-share-this"')
        self.assertEqual(pm.sensitive_inputs(Bundle([Item.local(self.note)])),['note.txt'])


class PreviewTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        stub = patch.object(storage,'DATA',self.root)
        stub.start()
        self.addCleanup(stub.stop)
        self.chats = storage.Chats()
        self.item = Item('Clipboard 2.png','image',mime='image/png',image=b'large view',preview=b'thumbnail')
        self.log = [['You','Attached · Clipboard 2.png']]

    def add(self):
        path = self.chats.update(None,self.log,[],'',items=[self.item])
        card = self.chats.records[path]['attachments']['0'][0]
        return path,card['preview']

    def test_persist_reopen_delete(self):
        path,key = self.add()
        other,k = self.add()
        self.assertEqual(self.chats.preview(path,key),b'thumbnail')
        self.assertTrue(self.chats.flush())
        self.assertNotIn('large view',path.read_text())
        self.assertNotIn('thumbnail',path.read_text())
        self.chats.update(path,self.log+[['Agent','Answer']],[],'')
        self.assertTrue(self.chats.flush())
        fresh = storage.Chats()
        data = fresh.records[path]
        self.assertEqual(storage.title(data),'Screenshot')
        self.assertEqual(storage.displayed(data['log'][0][1],data['attachments']['0'])[0],'')
        self.assertEqual(fresh.preview(path,key),b'thumbnail')
        self.assertEqual(fresh.preview(path,key,True),b'large view')
        self.assertIsNone(fresh.preview(other,key))
        self.assertIsNone(fresh.preview(path,'../bad'))
        folder = self.root/'previews'/path.name
        self.assertEqual(folder.stat().st_mode & 0o777,0o700)
        self.assertTrue(all(f.stat().st_mode & 0o777==0o600 for f in folder.iterdir()))
        fresh.delete(path)
        self.assertFalse(folder.exists())
        self.assertFalse(path.exists())
        self.assertEqual(fresh.preview(other,k),b'thumbnail')

    def test_retry(self):
        path,key = self.add()
        with patch.object(storage.os,'replace',side_effect=OSError('disk full')):
            self.assertFalse(self.chats.flush())
        self.assertEqual(self.chats.preview(path,key),b'thumbnail')
        self.assertTrue(self.chats.flush())
        self.assertEqual(storage.Chats().preview(path,key,True),b'large view')

    def test_old_chats(self):
        old = 'Describe the attached items.\n\nAttached · example.png'
        caption,cards = storage.displayed(old)
        self.assertEqual(caption,'')
        self.assertEqual(cards[0]['name'],'example.png')
        self.assertEqual(storage.auto_title([['You',old]]),'Example.png')
        text = 'Summarise this\n\nAttached · notes.pdf'
        self.assertEqual(storage.auto_title([['You',text]]),'Summarise this')
        self.assertEqual(storage.displayed('Plain text'),('Plain text',[]))

    def test_malformed_optional_cards(self):
        path = storage.save('chats',dict(log=self.log,attachments={'0':[None]}))
        self.assertEqual(storage.Chats().records[path]['attachments'],{})


class CapabilityTests(unittest.TestCase):
    """Every tool carries a risk class, and advice raises the review bar."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()

    def test_every_tool_has_a_risk(self):
        import toolkit
        self.assertEqual(set(toolkit.SPECS)-set(pm.RISK),set())
        self.assertEqual(pm.risk('not_a_tool'),'privileged')
        policy = pm.Policy('balanced',self.root,{'shell':True})
        self.assertIn('review',policy.reason(dict(action='not_a_tool'),False,self.root))

    def test_review_changes_raises_the_review_bar(self):
        settings = {'shell':True}
        relaxed = pm.Policy('balanced',self.root,settings)
        advised = pm.Policy('balanced',self.root,dict(settings,confirm_changes=True))
        created = dict(action='create',path='notes.md',content='hello')
        self.assertEqual(relaxed.reason(created,False,self.root),'')
        self.assertEqual(advised.reason(created,False,self.root),pm.CHANGE_REVIEW)
        self.assertEqual(advised.reason(dict(action='read',path='notes.md'),False,self.root),'')
        (self.root/'notes.md').write_text('hello')
        edited = dict(action='edit',path='notes.md',old='hello',new='goodbye',preview='goodbye')
        self.assertEqual(pm.Policy('autonomous',self.root,settings).reason(edited,False,self.root),'')
        self.assertEqual(pm.Policy('autonomous',self.root,dict(settings,confirm_changes=True))
                         .reason(edited,False,self.root),pm.CHANGE_REVIEW)
        # Ask always already reviews everything, so the advice flag changes nothing.
        self.assertIn('Ask always',pm.Policy('ask',self.root,dict(settings,confirm_changes=True))
                      .reason(created,False,self.root))

    def test_advice_never_removes_a_tool(self):
        self.assertEqual(set(engine.available()),set(engine.available(request='Explain how to install VLC')))
        self.assertIn('shell',engine.available(request='Explain how to install VLC'))

"""Exercise the installed UI under a disposable display with a simulated model."""
import sys
import json
import tempfile
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,'/usr/share/aliasaf-agent')
import app
import toolkit
from gi.repository import Gio
from test_attachments import png, pdf

with tempfile.TemporaryDirectory() as tmp:
    app.storage.DATA = Path(tmp)
    app.CONFIG = Path(tmp)/'settings.json'
    agent = app.Agent(application_id='io.github.aliasaf_web.Agent')
    agent.register(None)
    print('GTK · Chat window and settings',flush=True)
    agent.activate()
    assert agent.win.get_visible()
    assert not agent.copy_chat.get_sensitive()
    assert not agent.status.get_visible()
    assert not agent.recent_rows and not agent.chats.records
    assert agent.search.get_placeholder_text()=='Search chats'
    assert agent.side.get_last_child() is agent.settings
    assert agent.settings.get_prev_sibling() is agent.controls
    assert agent.controls.get_child().get_label()=='Tools and approvals'
    assert agent.settings.get_child().get_label()=='Provider Settings'
    assert isinstance(agent.entry.editor, app.Gtk.TextView)
    assert agent.title_label.get_label()=='New chat'
    assert agent.folder.get_parent() is agent.entry.picker.get_parent()
    assert agent.entry.tray.button.get_parent() is agent.folder.get_parent()
    agent.entry.set_text('one\ntwo\nthree\nfour')
    assert agent.entry.viewport.get_min_content_height() > 42
    assert agent.entry.get_text().count('\n') == 3
    agent.entry.set_text('')
    assert not agent.entry.button.get_sensitive()
    agent.split.set_show_sidebar(False)
    agent.split.set_show_sidebar(True)
    local = agent.catalog.providers['local']
    local.update(enabled=True,models=['test'])
    agent.catalog.select(['local','test'])
    agent.model_title()
    agent.models.render()
    assert agent.entry.model_name.get_label()=='test'
    editor = app.provider_ui.Editor(agent)
    assert editor.dialog.get_title()=='Provider Settings'
    editor.dialog.force_close()
    assert agent.catalog.approval_mode=='balanced'
    def set_mode(index):
        agent.controls.emit('clicked')
        dialog = agent.win.get_visible_dialog()
        assert dialog.get_title()=='Tools and approvals'
        agent.mode_row.set_selected(index)
        dialog.force_close()
        expected = ('ask','balanced','autonomous')[index]
        assert agent.catalog.approval_mode==expected
        assert app.pv.Catalogue(json.loads(app.CONFIG.read_text())).approval_mode==expected
    set_mode(0)
    agent.set_workspace(Path(tmp))
    def call(name,**args):
        return toolkit.decode(dict(content=None,tool_calls=[
            dict(id='call1',type='function',function=dict(name=name,arguments=args))]))
    answers = iter([call('list',path='.'), 'Finished'])
    app.engine.chat = lambda *_: next(answers)
    agent.entry.set_text('Show files')
    agent.send()
    first = agent.active_chat
    assert agent.title_label.get_label()=='Show files'
    assert first.exists() and agent.recent_rows[first].has_css_class('current-chat')
    assert app.storage.Chats().records[first]['log']==[['You','Show files']]
    context = app.GLib.MainContext.default()
    approved = False
    while agent.job:
        context.iteration(True)
        dialog = agent.win.get_visible_dialog()
        if dialog and not approved:
            assert dialog.get_default_response() == 'cancel'
            dialog.emit('response','allow')
            dialog.force_close()
            approved = True
    assert approved and agent.history[-1]['content']=='Finished'
    reply = agent.log.get_last_child()
    assert reply.get_first_child().get_next_sibling().get_text()=='Finished'
    agent.add('Agent','Use **GNOME Software** to install Chromium.')
    reply = agent.log.get_last_child()
    assert reply.get_first_child().get_next_sibling().get_text()=='Use GNOME Software to install Chromium.'
    print('GTK · Moving and recycling files',flush=True)
    (Path(tmp)/'smoke-file.txt').write_text('smoke')
    answers = iter([call('move',path='smoke-file.txt',to='moved.txt'),'Moved'])
    app.engine.chat = lambda *_: next(answers)
    agent.entry.set_text('Move smoke-file.txt to moved.txt')
    agent.send()
    reviewed = False
    while agent.job:
        context.iteration(True)
        dialog = agent.win.get_visible_dialog()
        if dialog and not reviewed:
            assert dialog.get_heading()=='Move this item?'
            preview = dialog.get_extra_child().get_child()
            if isinstance(preview,app.Gtk.Viewport):
                preview = preview.get_child()
            assert 'smoke-file.txt' in preview.get_text() and 'moved.txt' in preview.get_text()
            dialog.emit('response','allow')
            dialog.force_close()
            reviewed = True
    assert reviewed and (Path(tmp)/'moved.txt').exists() and not (Path(tmp)/'smoke-file.txt').exists()
    assert [title for title,_ in agent.transcript][-2:]==['Move','Agent']
    agent.entry.set_text('tell me how to install chromium')
    with patch.object(app.pv,'chat',return_value='sudo apt install chromium') as advice:
        agent.send()
        reviewed = False
        while agent.job:
            context.iteration(True)
            dialog = agent.win.get_visible_dialog()
            if dialog and not reviewed:
                assert dialog.get_heading()=='Check system details?'
                dialog.emit('response','allow')
                dialog.force_close()
                reviewed = True
        assert reviewed
        advice.assert_called_once()
        # The catalogue is complete; approvals decide what may run. Advice must
        # never turn into an installation without one.
        assert 'propose_install' in str(advice.call_args.args[4])
        assert not [title for title,_ in agent.transcript if title=='Package']
    assert 'sudo apt install chromium' in agent.transcript[-1][1]
    assert agent.last_package=='chromium'
    assert agent.copy_chat.get_sensitive()
    agent.copy_chat.emit('clicked')
    copied = []
    def read_copy(clipboard,result):
        copied.append(clipboard.read_text_finish(result))
    agent.win.get_clipboard().read_text_async(None,read_copy)
    while not copied:
        context.iteration(True)
    assert copied == [app.fmt.transcript_text(agent.transcript)]
    assert copied[0].startswith('You\nShow files') and 'sudo apt install chromium' in copied[0]
    saved = app.storage.Chats()
    assert saved.recent()==[first]
    assert saved.records[first]['history']==agent.history
    assert saved.records[first]['log']==agent.transcript
    before = first.stat().st_mtime_ns
    agent.clear()
    assert agent.last_package is None
    assert not agent.recent_rows[first].has_css_class('current-chat')
    assert not agent.copy_chat.get_sensitive()
    agent.recent_rows[first].open.emit('clicked')
    assert first.stat().st_mtime_ns==before
    assert agent.transcript==saved.records[first]['log']
    assert agent.last_package=='chromium'
    assert agent.copy_chat.get_sensitive()
    print('GTK · Package approvals and follow-ups',flush=True)
    # Replay the reported exchange without touching the machine's packages.
    with patch.object(app.packages,'command') as command, patch.object(app.pv,'chat') as model:
        present = (0,'install ok installed\t123.0-1')
        command.side_effect = [present,present,present,
            (0,'  Candidate: 123.0-1\n        500 https://example.org trixie/main amd64 Packages')]
        for prompt in ('install chromium','what version?','is it the latest'):
            approved = False
            agent.entry.set_text(prompt)
            agent.send()
            while agent.job:
                context.iteration(True)
                dialog = agent.win.get_visible_dialog()
                if dialog and not approved:
                    approved = True
                    assert dialog.get_heading() in ('Check installation?','Check for updates?')
                    dialog.emit('response','allow')
                    dialog.force_close()
            assert agent.transcript[-1][0]=='Package'
            assert 'chromium 123.0-1' in agent.transcript[-1][1]
        assert 'local APT lists' in agent.transcript[-1][1]
        model.assert_not_called()
        assert app.storage.Chats().recent()==[first]
    agent.clear()
    set_mode(1)
    agent.policy['local'] = True
    downloads = Path(tmp)/'Downloads'
    downloads.mkdir()
    (downloads/'demo').mkdir()
    agent.places['Downloads'] = downloads
    agent.entry.set_text('tell me what is in my downloads folder')
    agent.send()
    while agent.job:
        context.iteration(True)
    assert 'demo' in agent.transcript[-1][1]
    assert not agent.history
    second = agent.active_chat
    assert app.storage.Chats().recent()==[second,first]
    assert agent.recent.get_first_child() is agent.recent_rows[second]
    agent.search.set_text('demo')
    agent.filter_recents()
    assert agent.recent_rows[second].get_visible()
    assert not agent.recent_rows[first].get_visible()
    agent.search.set_text('no such transcript')
    agent.filter_recents()
    assert not agent.recent_rows[second].get_visible()
    agent.clear()
    assert not agent.policy['local']
    agent.policy['web'] = True
    sample = 'Example headline\n30 Dec 2026 · 21:03 UTC\nDescription\nhttps://example.org/article'
    app.actions.news = lambda _: sample
    app.engine.search = lambda _: sample
    for prompt,title in [('tell me the latest news','News'),('search online for Debian','Search')]:
        agent.entry.set_text(prompt)
        agent.send()
        while agent.job:
            context.iteration(True)
        assert agent.transcript[-1] == [title,sample]
        block = agent.log.get_last_child()
        card = block.get_last_child().get_prev_sibling()
        link = card.get_last_child()
        assert isinstance(link,app.Gtk.LinkButton)
        assert link.get_uri() == 'https://example.org/article'
    print('GTK · Research and workspace tools',flush=True)
    # Connected conversations should answer in context and keep sources accessible.
    agent.clear()
    def exchange(prompt,replies,headings=()):
        calls = iter(replies)
        expected = list(headings)
        with patch.object(app.pv,'chat',side_effect=lambda *_:next(calls)):
            agent.entry.set_text(prompt)
            agent.send()
            seen = None
            while agent.job:
                context.iteration(True)
                dialog = agent.win.get_visible_dialog()
                if dialog and dialog is not seen:
                    seen = dialog
                    assert dialog.get_heading()==expected.pop(0)
                    dialog.emit('response','allow')
                    dialog.force_close()
        assert not expected
        assert agent.transcript[-1][0]=='Agent',agent.transcript[-1]

    exchange('Who are you?', ['I am Agent.'])
    exchange('What is the latest research on this topic?',
             [call('search',query='example research'),'Read [this study](https://example.org/article).'])
    sources = agent.log.get_last_child().get_prev_sibling()
    assert isinstance(sources, app.Gtk.Expander)
    sources.set_expanded(True)
    assert sources.get_child().get_last_child().get_prev_sibling().get_last_child().get_uri()=='https://example.org/article'
    assert 'example.org/article' in agent.history[-1]['evidence']
    article = Path(tmp)/'draft.md'
    article.write_text('old sentence')
    exchange('Revise draft.md', [call('read',path='draft.md'),
            call('edit',path='draft.md',old='old sentence',new='new sentence'), 'Verified.'],
            ['Apply this file change?'])
    assert article.read_text()=='new sentence'
    exchange('Search for news', [call('news',query='top stories'),'Latest news.'])
    exchange('Create hello.txt', [call('create',path='hello.txt',content='Hi'),'Saved.'])
    assert (Path(tmp)/'hello.txt').read_text()=='Hi'
    set_mode(2)
    exchange('Revise hello.txt', [call('read',path='hello.txt'),
             call('edit',path='hello.txt',old='Hi',new='Hello'),'Updated.'])
    assert (Path(tmp)/'hello.txt').read_text()=='Hello'
    exchange('Run pwd',[call('shell',command='pwd'),'Checked.'])
    set_mode(1)
    other = agent.active_chat
    agent.restore_chat(second)
    assert agent.recent.get_first_child() is agent.recent_rows[other]
    exchange('Hello again', ['Hello.'])
    assert agent.active_chat==second and app.storage.Chats().recent()[0]==second
    row = agent.recent_rows[second]
    assert agent.recent.get_first_child() is row
    row.menu.popup()
    options = row.menu.get_popover().get_child()
    options.get_first_child().emit('clicked')
    dialog = agent.win.get_visible_dialog()
    assert dialog.get_heading()=='Rename chat'
    dialog.get_extra_child().set_text('My research')
    dialog.emit('response','rename')
    dialog.force_close()
    assert row.title.get_label()=='My research'
    assert agent.title_label.get_label()=='My research'
    agent.search.set_text('my research')
    agent.filter_recents()
    assert row.get_visible()
    exchange('Thanks', ['You are welcome.'])
    assert app.storage.Chats().records[second]['title']=='My research'
    for response in ('cancel','delete'):
        row.menu.popup()
        row.menu.get_popover().get_child().get_last_child().emit('clicked')
        dialog = agent.win.get_visible_dialog()
        assert dialog.get_heading()=='Delete chat?' and dialog.get_default_response()=='cancel'
        dialog.emit('response',response)
        dialog.force_close()
        assert second.exists()==(response=='cancel')
    assert agent.active_chat is None and not agent.transcript
    assert second not in agent.recent_rows and first.exists() and other.exists()
    agent.restore_chat(first)
    agent.title_button.emit('clicked')
    dialog = agent.win.get_visible_dialog()
    assert dialog.get_heading()=='Rename chat'
    dialog.get_extra_child().set_text('Working notes')
    dialog.emit('response','rename')
    dialog.force_close()
    assert agent.title_label.get_label()=='Working notes'
    assert agent.recent_rows[first].title.get_label()=='Working notes'
    snapshot = agent.transcript.copy()
    agent.set_workspace(downloads)
    assert agent.transcript==snapshot and agent.active_chat==first
    assert agent.entry.folder_name.get_label()=='Downloads'
    agent.restore_chat(other)
    assert agent.root==Path(tmp)
    agent.restore_chat(first)
    assert agent.root==downloads and agent.title_label.get_label()=='Working notes'
    agent.clear()
    assert agent.root==downloads and agent.title_label.get_label()=='New chat'
    print('GTK · Attachments and image previews',flush=True)
    tray = agent.entry.tray
    assert not tray.preview.get_visible()
    page = Path(tmp)/'example.pdf'
    page.write_bytes(pdf())
    docs = Path(tmp)/'docs'
    docs.mkdir()
    (docs/'file.md').write_text('Private report')
    dropped = app.Gdk.FileList.new_from_list([Gio.File.new_for_path(str(p)) for p in (page,docs)])
    assert tray.drop(None,dropped,0,0)
    while tray.pending:
        context.iteration(True)
    assert tray.preview.get_visible() and len(tray.items)==2 and agent.entry.button.get_sensitive()
    assert agent.root==downloads
    tray.row.get_first_child().get_last_child().emit('clicked')
    assert [i.name for i in tray.items]==['docs']
    tray.files([Gio.File.new_for_path(str(page))])
    while tray.pending:
        context.iteration(True)
    clipboard = agent.win.get_clipboard()
    clipboard.set('plain text')
    assert not tray.paste()
    texture = app.Gdk.Texture.new_from_bytes(app.GLib.Bytes.new(png()))
    clipboard.set_content(app.Gdk.ContentProvider.new_for_value(texture))
    assert agent.entry.key_press(None,app.Gdk.KEY_v,0,app.Gdk.ModifierType.CONTROL_MASK,agent.send)
    while len(tray.items)<3:
        context.iteration(True)
    assert tray.items[-1].preview
    tray.row.get_last_child().get_last_child().emit('clicked')
    clipboard.set_content(app.Gdk.ContentProvider.new_for_bytes('image/png',app.GLib.Bytes.new(png())))
    assert tray.paste()
    while len(tray.items)<3:
        context.iteration(True)
    assert tray.items[-1].preview
    assert agent.entry.destination.get_visible()
    assert 'Local LLM' in agent.entry.destination.get_label()
    agent.entry.set_text('Compare all three')
    with patch.object(app.pv,'chat',side_effect=[call('attached',folder_id='1',relative='file.md'),'Done.']) as chat:
        agent.send()
        while agent.job:
            context.iteration(True)
            assert not agent.win.get_visible_dialog()
        assert chat.call_count==2,agent.transcript
        parts = chat.call_args_list[0].args[3][1]['content']
        assert 'Test document' in parts[0]['text'] and 'Private report' not in parts[0]['text']
        assert parts[1]['image_url']['url'].startswith('data:image/png;base64,')
        assert 'Private report' in str(chat.call_args.args[3][-1])
    assert not tray.items and not tray.preview.get_visible()
    saved = agent.active_chat.read_text()
    assert 'example.pdf' in saved and 'Private report' not in saved and 'Test document' not in saved
    assert 'base64' not in saved and agent.root==downloads
    assert agent.transcript[-1]==['Agent','Done.']
    assert agent.title_label.get_label()=='Compare all three'
    assert not agent.entry.destination.get_visible()
    shared = agent.active_chat
    agent.clear()
    agent.restore_chat(shared)
    block = agent.welcome.get_next_sibling()
    assert isinstance(block.get_first_child(),app.Gtk.Box)
    image_button = block.get_first_child().get_next_sibling().get_next_sibling()
    assert isinstance(image_button.get_child(),app.Gtk.Picture)
    assert image_button.get_next_sibling().get_label()=='Compare all three'
    image_button.emit('clicked')
    dialog = agent.win.get_visible_dialog()
    assert dialog.get_title().startswith('Clipboard')
    dialog.force_close()
    agent.clear()
    tray.drop(None,texture,0,0)
    while tray.pending:
        context.iteration(True)
    exchange('', ['A blue image.'])
    assert agent.title_label.get_label()=='Screenshot'
    assert 'Describe the attached items.' not in agent.active_chat.read_text()
    assert isinstance(agent.welcome.get_next_sibling().get_first_child().get_child(),app.Gtk.Picture)
    agent.clear()
    secret = Path(tmp)/'credentials.txt'
    secret.write_text('password=example-secret')
    tray.files([Gio.File.new_for_path(str(secret))])
    while tray.pending:
        context.iteration(True)
    with patch.object(app.pv,'chat') as model:
        agent.send()
        while agent.job:
            context.iteration(True)
        dialog = agent.win.get_visible_dialog()
        assert dialog.get_heading()=='Share sensitive files?'
        dialog.emit('response','cancel')
        dialog.force_close()
        model.assert_not_called()
    assert tray.items and not agent.active_chat
    agent.clear()
    tray.drop(None,dropped,0,0)
    agent.clear()
    assert not tray.items and not tray.pending
    agent.controls.emit('clicked')
    dialog = agent.win.get_visible_dialog()
    assert dialog.get_title()=='Tools and approvals'
    dialog.force_close()
    print('GTK · Interrupted work, denial and resume',flush=True)
    # Simulate a provider failure after a durable change and reopen the chat.
    agent.clear()
    agent.set_workspace(Path(tmp))
    agent.entry.set_text('Write progress.txt and summarise it')
    denied = app.HTTPError('https://example.invalid/',429,'Rate limit',{},None)
    with patch.object(app.pv,'chat',side_effect=[call('create',path='progress.txt',content='checkpoint'),denied]) as model:
        agent.send()
        while agent.job:
            context.iteration(True)
        assert model.call_count==2 and agent.transcript[-1][0]=='Provider error'
        assert str(tmp) not in str(model.call_args.args[3][-1])
    assert (Path(tmp)/'progress.txt').read_text()=='checkpoint'
    interrupted = agent.active_chat
    restored = app.storage.Chats().records[interrupted]['history']
    assert restored[-1]['interrupted'] and 'progress.txt' in restored[-1]['evidence']
    assert 'checkpoint' not in str(restored)
    agent.clear()
    agent.restore_chat(interrupted)
    with patch.object(app.pv,'chat',return_value='It was written.') as model:
        agent.entry.set_text('try again')
        agent.send()
        while agent.job:
            context.iteration(True)
        sent = model.call_args.args[3]
        assert sent[-3]['content']=='Write progress.txt and summarise it'
        assert 'interrupted' in sent[-2]['content'] and 'progress.txt' in sent[-2]['content']
        assert not agent.history[-1].get('interrupted')

    # Read an ordinary filename with a sensitive payload. Denial must prevent a second model call.
    agent.clear()
    (Path(tmp)/'draft.txt').write_text('password=synthetic-value')
    with patch.object(app.pv,'chat',return_value=call('read',path='draft.txt')) as model:
        agent.entry.set_text('Read draft.txt')
        agent.send()
        while not agent.win.get_visible_dialog():
            context.iteration(True)
        dialog = agent.win.get_visible_dialog()
        assert dialog.get_heading()=='Share sensitive text?'
        assert 'credential' in dialog.get_body()
        dialog.emit('response','cancel')
        dialog.force_close()
        while agent.job:
            context.iteration(True)
        model.assert_called_once()
        assert 'synthetic-value' not in agent.active_chat.read_text()
        assert agent.transcript[-1][1]=='Sharing cancelled.'
        assert 'Approval declined' in agent.history[-1]['content']

    # A late Allow from an old dialog must never authorise a stopped job.
    agent.clear()
    set_mode(0)
    with patch.object(app.pv,'chat',return_value=call('mkdir',path='must-not-run')):
        agent.entry.set_text('Make a folder')
        agent.send()
        while not agent.win.get_visible_dialog():
            context.iteration(True)
        dialog = agent.win.get_visible_dialog()
        assert 'Ask always' in dialog.get_body()
        agent.send()
        dialog.emit('response','allow')
        dialog.force_close()
        assert not agent.job and agent.transcript[-1][0]=='Stopped'
    set_mode(1)
    agent.clear()
    agent.controls.emit('clicked')
    dialog = agent.win.get_visible_dialog()
    assert agent.budget_row.get_selected()==1
    agent.budget_row.set_selected(0)
    assert json.loads(app.CONFIG.read_text())['action_budget']==8
    dialog.force_close()
    exchange('Make these folders',[call('mkdir',path=f'part{i}') for i in range(9)])
    assert 'Paused after 8 of 8' in agent.transcript[-1][1]
    assert agent.history[-1]['interrupted']
    assert not (Path(tmp)/'part8').exists()
    exchange('continue',[call('mkdir',path='part8'),'Finished'])
    assert (Path(tmp)/'part8').is_dir()
    assert not (Path(tmp)/'must-not-run').exists()
    print('GTK · Direct pages, clickable citations and chat copy',flush=True)
    agent.clear()
    repo = 'https://github.com/aliasaf-web/agent'
    question = 'tell me how to install '+repo
    with patch.object(app.engine.webpage,'read',return_value=repo+'\nInstall\nUse the example package.') as page, \
         patch.object(app.engine,'search') as search:
        exchange(question,[call('search',query='unrelated'), 'Download and install the package.'])
        assert page.call_count==1 and page.call_args.args[0]==repo
        assert page.call_args.args[1] is not None
        search.assert_not_called()
    assert [t for t,_ in agent.transcript]==['You','Page results','Agent']
    assert repo in agent.transcript[-1][1]
    assert 'Use the example package' not in app.fmt.transcript_text(agent.transcript)
    for reload in (False,True):
        if reload:
            chat=agent.active_chat
            agent.clear()
            agent.restore_chat(chat)
        response = agent.log.get_last_child()
        page = response.get_prev_sibling()
        assert isinstance(page,app.Gtk.Expander) and not page.get_expanded()
        assert page.get_label()=='Read · github.com'
        assert page.get_child().get_first_child().get_next_sibling().get_uri()==repo
        assert 'href="'+repo+'"' in response.get_last_child().get_prev_sibling().get_label()
    print('GTK · Software choice, approval, cancellation and version follow-up',flush=True)
    user='install light video player on my pc'
    reason='A compact option for local playback.'
    for response in ('cancel','allow'):
        agent.clear()
        suggestion=call('propose_install',package='mpv',reason=reason)
        results=[(0,'mpv - simple video player'),(0,'unknown ok not-installed'),
                 (0,'Inst library (1 Debian [amd64])\nInst mpv (2.0-1 Debian [amd64])'),
                 (0,'Package: mpv\nVersion: 2.0-1\nDescription: small video player')]
        present=(0,'install ok installed\t2.0-1')
        if response=='allow':
            results.extend([(0,'Done'),present])
        with patch.object(app.packages,'command',side_effect=results) as command, \
             patch.object(app.pv,'chat',side_effect=['I cannot install software directly. Try Windows.',suggestion]) as chat:
            agent.entry.set_text(user)
            agent.send()
            reviewed=False
            while agent.job:
                context.iteration(True)
                dialog=agent.win.get_visible_dialog()
                if dialog and not reviewed:
                    reviewed=True
                    assert dialog.get_heading()=='Install mpv?'
                    assert dialog.get_default_response()=='cancel'
                    preview=dialog.get_extra_child().get_child()
                    if isinstance(preview,app.Gtk.Viewport):
                        preview=preview.get_child()
                    for detail in (reason,'mpv 2.0-1','library','small video player'):
                        assert detail in preview.get_text()
                    assert command.call_count==4
                    dialog.emit('response',response)
                    dialog.force_close()
            assert reviewed and chat.call_count==2 and not agent.installing
            assert 'propose_install' in str(chat.call_args.args[4])
            assert 'mpv - simple video player' in str(chat.call_args.args[3])
            assert len(agent.transcript)==2 and agent.transcript[-1][0]=='Package'
            assert '2.0-1' not in str(agent.history)
            if response=='cancel':
                assert 'cancelled' in agent.transcript[-1][1] and command.call_count==4
            else:
                assert agent.transcript[-1][1]=='Installed and verified mpv 2.0-1.'
                assert command.call_args_list[-2].args[0][-1]=='mpv=2.0-1'
                assert command.call_count==6
    saved_install=agent.active_chat
    agent.clear()
    agent.restore_chat(saved_install)
    assert agent.last_package=='mpv'
    with patch.object(app.packages,'command',return_value=present) as command,patch.object(app.pv,'chat') as chat:
        agent.entry.set_text('what version?')
        agent.send()
        while agent.job:
            context.iteration(True)
        chat.assert_not_called()
        assert command.call_args.args[0][-1]=='mpv'
        assert 'mpv 2.0-1' in agent.transcript[-1][1]
    agent.clear()
    agent.policy['shell']=False
    with patch.object(app.packages,'command') as command, patch.object(app.pv,'chat') as chat:
        agent.entry.set_text(user)
        agent.send()
        while agent.job:
            context.iteration(True)
        assert 'disabled' in agent.transcript[-1][1]
        chat.assert_not_called()
        command.assert_not_called()
    agent.win.close()

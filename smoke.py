"""Exercise the installed UI under a disposable display with a simulated model."""
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,'/usr/share/aliasaf-agent')
import app
import toolkit

with tempfile.TemporaryDirectory() as tmp:
    app.storage.DATA = Path(tmp)
    app.CONFIG = Path(tmp)/'settings.json'
    agent = app.Agent(application_id='io.github.aliasaf_web.Agent')
    agent.register(None)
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
    agent.root = Path(tmp)
    def call(name,**args):
        return toolkit.decode(dict(content=None,tool_calls=[
            dict(id='call1',type='function',function=dict(name=name,arguments=args))]))
    answers = iter([call('list',path='.'), 'Finished'])
    app.engine.chat = lambda *_: next(answers)
    agent.entry.set_text('Show files')
    agent.send()
    first = agent.active_chat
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
    agent.entry.set_text('tell me how to install chromium')
    with patch.object(app.pv,'chat',return_value='sudo apt install chromium') as advice:
        agent.send()
        while agent.job:
            context.iteration(True)
        advice.assert_called_once()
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
                    assert dialog.get_heading() in ('Check installation?','Check for a package update?')
                    dialog.emit('response','allow')
                    dialog.force_close()
            assert agent.transcript[-1][0]=='Package'
            assert 'chromium 123.0-1' in agent.transcript[-1][1]
        assert 'local APT lists' in agent.transcript[-1][1]
        model.assert_not_called()
        assert app.storage.Chats().recent()==[first]
    agent.clear()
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
             [call('search',query='example research'),'Read [this study](https://example.org/article).'],
             ['Search the web?'])
    sources = agent.log.get_last_child().get_prev_sibling()
    assert isinstance(sources, app.Gtk.Expander)
    sources.set_expanded(True)
    assert sources.get_child().get_last_child().get_prev_sibling().get_last_child().get_uri()=='https://example.org/article'
    assert 'example.org/article' in agent.history[-1]['evidence']
    article = Path(tmp)/'draft.md'
    article.write_text('old sentence')
    exchange('Revise draft.md', [call('read',path='draft.md'),
            call('edit',path='draft.md',old='old sentence',new='new sentence'), 'Verified.'],
            ['Read file?', 'Apply this file change?'])
    assert article.read_text()=='new sentence'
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
    agent.controls.emit('clicked')
    dialog = agent.win.get_visible_dialog()
    assert dialog.get_title()=='Tools and approvals'
    dialog.force_close()
    agent.win.close()

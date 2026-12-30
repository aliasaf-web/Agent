"""Exercise the installed UI under a disposable display with a simulated model."""
import sys
import tempfile
from pathlib import Path
sys.path.insert(0,'/usr/share/aliasaf-agent')
import app

with tempfile.TemporaryDirectory() as tmp:
    app.storage.DATA = Path(tmp)
    app.CONFIG = Path(tmp)/'settings.json'
    agent = app.Agent(application_id='io.github.aliasaf_web.Agent')
    agent.register(None)
    agent.activate()
    assert agent.win.get_visible()
    assert not agent.status.get_visible()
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
    answers = iter(['{"action":"list","path":"."}', 'Finished'])
    app.engine.chat = lambda *_: next(answers)
    agent.entry.set_text('Show files')
    agent.send()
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
    agent.send()
    assert 'sudo apt install chromium' in agent.transcript[-1][1]
    assert agent.last_package=='chromium'
    agent.clear()
    assert agent.last_package is None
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
    app.storage.DATA = Path(tmp)
    agent.save_chat()
    assert list(app.storage.items('chats'))
    agent.search.set_text('demo')
    agent.filter_recents()
    assert agent.recent_rows[0][0].get_visible()
    agent.search.set_text('no such transcript')
    agent.filter_recents()
    assert not agent.recent_rows[0][0].get_visible()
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
    agent.win.close()

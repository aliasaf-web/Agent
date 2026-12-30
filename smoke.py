"""Exercise the installed UI under a disposable display with a simulated model."""
import sys
import tempfile
from pathlib import Path
sys.path.insert(0,'/usr/share/aliasaf-agent')
import app

with tempfile.TemporaryDirectory() as tmp:
    app.CONFIG = Path(tmp)/'settings.json'
    agent = app.Agent(application_id='io.github.aliasaf_web.Agent')
    agent.register(None)
    agent.activate()
    assert agent.win.get_visible()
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
    app.storage.DATA = Path(tmp)
    agent.save_item('chats')
    assert list(app.storage.items('chats'))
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
        card = agent.log.get_last_child()
        link = card.get_last_child().get_prev_sibling()
        assert isinstance(link,app.Gtk.LinkButton)
        assert link.get_uri() == 'https://example.org/article'
    agent.win.close()

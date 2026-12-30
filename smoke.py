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
    agent.win.close()

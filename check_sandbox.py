"""Prove the reviewed shell is confined when this runner can provide a sandbox."""
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from threading import Event

sys.path.insert(0,'/usr/share/aliasaf-agent')
import engine
import sandbox

REQUIRED = "--require" in sys.argv


def check():
    if not sandbox.available():
        print('Bubblewrap unavailable on this runner; reviewed commands run unconfined.')
        return 1 if REQUIRED else 0
    with TemporaryDirectory() as folder:
        root = Path(folder).resolve()
        inside = engine.shell('printf hi > inside.txt && printf %s "$HOME"',root,Event())
        assert 'Exit 0' in inside, inside
        assert (root/'inside.txt').read_text()=='hi', 'workspace write failed'
        assert inside.endswith(str(root)), 'HOME is not the workspace: '+inside
        target = '/usr/share/aliasaf-agent/sandbox-probe'
        refused = engine.shell('printf x > '+target,root,Event())
        assert not Path(target).exists(), 'a read-only path was written'
        assert 'Exit 0' not in refused, 'the system was writable: '+refused
        listing = engine.shell('ls /etc/os-release',root,Event())
        assert 'Exit 0' in listing, 'the system is not readable: '+listing
        print('Sandbox verified with',sandbox.name())
    return 0


raise SystemExit(check())

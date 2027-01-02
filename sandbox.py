"""Run a command inside the smallest filesystem it needs.

A command that only reads can run where nothing is writable: the kernel then
proves it cannot change this computer, which is what lets it skip review.
"""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

BWRAP = 'bwrap'
# Read-only system paths a command may need, then whatever else this machine
# puts its programs in. The list is a starting point, not a filter: every
# directory on the session's PATH is added too, and the whole home folder is
# visible read-only, so an unfamiliar layout still works.
RO = ('/usr','/bin','/sbin','/lib','/lib64','/lib32','/libx32','/etc','/opt','/nix',
      '/snap','/usr/local','/var','/run','/boot','/srv','/media','/mnt')
BASE = ('--die-with-parent','--new-session','--unshare-pid','--unshare-ipc','--unshare-uts')
EXTRA = ('--unshare-cgroup-try',)
SELF_TEST = ('/bin/true',)
# Must fail to write when the workspace is mounted read-only.
RO_TEST = ('/bin/sh','-c','touch .probe 2>/dev/null && exit 9; exit 0')
OFF = ('0','off','no','false')
_state = {}


def binary():
    try:
        return shutil.which(BWRAP)
    except OSError:
        return None


def path(value=None):
    """The PATH a command gets, and the folders it therefore needs mounted."""
    folders = []
    for folder in (value or os.environ.get('PATH') or '').split(os.pathsep):
        if folder.startswith('/') and folder.rstrip('/') and folder not in folders:
            folders.append(folder)
    for folder in ('/usr/local/sbin','/usr/local/bin','/usr/sbin','/usr/bin',
                   '/sbin','/bin','/snap/bin'):
        if folder not in folders:
            folders.append(folder)
    return ':'.join(folders)


def visible(root,value=None):
    """Read-only folders to expose: the system, the home folder and the PATH."""
    root = str(Path(root).resolve())
    found = []
    for item in list(RO)+[os.path.expanduser('~')]+path(value).split(':'):
        if not item or item in found:
            continue
        try:
            if not Path(item).is_dir():
                continue
        except OSError:
            continue
        # A folder inside the workspace is already visible through its own mount.
        if root==item or item.startswith(root.rstrip('/')+'/'):
            continue
        found.append(item)
    return found


def build(argv,root,binary_path=None,unshare_cgroup=True,read_only=False,path_value=None):
    """The exact process we would start. Pure, so the shape can be tested."""
    root = str(Path(root).resolve())
    routing = path(path_value)
    args = [binary_path or binary() or BWRAP]
    args += list(BASE)+['--unshare-net']
    if unshare_cgroup:
        args += list(EXTRA)
    args += ['--cap-drop','ALL','--clearenv','--setenv','PATH',routing,
             '--setenv','HOME',root]
    for name in ('USER','LANG','LC_ALL'):
        value = os.environ.get(name)
        if value and '\n' not in value and len(value)<=64:
            args += ['--setenv',name,value]
    # Network and host services require a separate, reviewed host request.
    for item in visible(root,path_value):
        if item in ('/mnt','/media','/srv','/run','/boot','/var') or Path(item).is_relative_to(Path.home()):
            continue
        args += ['--ro-bind',item,item]
    for item in ('/var/lib','/var/cache'):
        if Path(item).is_dir() and item!=root:
            args += ['--ro-bind',item,item]
    args += ['--proc','/proc','--dev','/dev','--tmpfs','/tmp',
             '--ro-bind' if read_only else '--bind',root,root,'--chdir',root,'--']
    return args+list(argv)


def verify():
    """Prove the sandbox works here before using it. Result is cached."""
    path = binary()
    if not path:
        return ''
    for unshare in (True,False):
        with tempfile.TemporaryDirectory() as folder:
            try:
                result = subprocess.run(build(list(SELF_TEST),folder,path,unshare),
                                        stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,
                                        stderr=subprocess.DEVNULL,timeout=10,cwd='/',
                                        env={'PATH':'/usr/bin:/bin'})
            except (OSError,subprocess.SubprocessError):
                continue
        if result.returncode==0:
            _state['cgroup'] = unshare
            return 'bubblewrap' if unshare else 'bubblewrap without cgroup isolation'
    return ''


def readonly():
    """Prove once that a read-only run really cannot write on this machine."""
    if 'readonly' not in _state:
        _state['readonly'] = False
        path = binary()
        if path and available():
            with tempfile.TemporaryDirectory() as folder:
                try:
                    result = subprocess.run(
                        build(list(RO_TEST),folder,path,_state.get('cgroup',True),True),
                        stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,timeout=10,cwd='/',
                        env={'PATH':'/usr/bin:/bin'})
                    _state['readonly'] = result.returncode==0
                except (OSError,subprocess.SubprocessError):
                    _state['readonly'] = False
    return _state['readonly']


def name():
    if 'name' not in _state:
        _state['name'] = verify()
    return _state['name']


def available():
    return bool(name())


def enabled():
    """Users can turn confinement off for a command that needs the whole machine."""
    if os.environ.get('AGENT_SANDBOX','').strip().casefold() in OFF:
        return False
    return available()


def reset():
    """Forget a previous probe. Used by tests and after a failed command."""
    _state.clear()


def wrap(argv,root,read_only=False,path=None):  # noqa: A002 - the argument names the command PATH
    """Prefix a command with the sandbox, or return None to run it directly."""
    if not enabled():
        return None
    if read_only and not readonly():
        return None
    return build(argv,root,binary(),_state.get('cgroup',True),read_only,path)

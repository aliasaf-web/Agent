"""Runtime version, private storage and bounded, content-free diagnostic events."""
from datetime import datetime,timezone
import json
import os
from pathlib import Path
import stat
import sys
import tempfile
import threading

UNKNOWN_VERSION = '0.0.0'


def read_version(path=None):
    """A missing or empty VERSION file must not stop the app from starting."""
    try:
        value = (path or Path(__file__).with_name('VERSION')).read_text(encoding='utf8').strip()
    except OSError:
        return UNKNOWN_VERSION
    return value or UNKNOWN_VERSION


VERSION = read_version()
USER_AGENT = 'AliasafAgent/'+VERSION
BUDGETS = (8,24,48)
DEFAULT_BUDGET = 24


def sync_directory(directory):
    fd = os.open(directory,os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def replace(path,content):
    """Write private bytes, including in the case of a new destination."""
    path = Path(path)
    path.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent,delete=False) as f:
            temporary = Path(f.name)
            f.write(content)
            f.flush()
            os.fsync(f.fileno())
        os.replace(temporary,path)
        temporary = None
        sync_directory(path.parent)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def write_json(path,data):
    replace(path,json.dumps(data,ensure_ascii=False).encode('utf8'))


# Only fixed event names are accepted, never arguments, exception text, paths or chat data.
EVENTS = frozenset(('start','automatic','allowed','denied','failed','success','stopped','limit',
                    'interrupted','uncaught','unavailable','retry','loop','cancelled'))
SUBJECTS = frozenset(('app','chat','provider','settings','preview','request','attachments',
    'list','info','find','read','create','mkdir','edit','shell','attached','context','sensitive',
    'search','news','page','system_info','package_status','package_search','propose_install','install','installed','latest','previous_result'))
MAX_LOG = 256*1024
_lock = threading.Lock()
_enabled = False
_verbose = False


def log_path():
    state = Path(os.getenv('XDG_STATE_HOME') or Path.home()/'.local/state')
    return state/'aliasaf-agent'/'events.log'


def event(subject,status):
    if not _enabled or subject not in SUBJECTS or status not in EVENTS:
        return
    now = datetime.now(timezone.utc).isoformat(timespec='seconds')
    line = f'{now} {VERSION} {subject} {status}\n'
    with _lock:
        try:
            if _verbose:
                print(line,end='',file=sys.stderr)
            path = log_path()
            path.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
            if path.parent.is_symlink() or path.parent.stat().st_uid!=os.getuid():
                return
            if path.exists() and path.lstat().st_size>=MAX_LOG:
                os.replace(path,path.with_suffix('.log.1'))
            fd = os.open(path,os.O_APPEND | os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK,0o600)
            try:
                info = os.fstat(fd)
                if stat.S_ISREG(info.st_mode) and info.st_uid==os.getuid() and info.st_nlink==1:
                    os.fchmod(fd,0o600)
                    os.write(fd,line.encode('ascii'))
            finally:
                os.close(fd)
        except (OSError,ValueError):
            pass  # A full or inaccessible state directory must never interrupt an action.


def configure(verbose=False):
    global _enabled,_verbose
    _enabled = True
    _verbose = verbose
    original = sys.excepthook
    def uncaught(kind,error,trace):
        event('app','uncaught')
        original(kind,error,trace)
    sys.excepthook = uncaught
    event('app','start')

"""Decide which operations can proceed without an additional user decision."""
from pathlib import Path
import re
from urllib.parse import unquote

MODES = ('ask','balanced','autonomous')
LABELS = ('Ask always','Balanced','Autonomous')
DESCRIPTIONS = (
    'Review each tool request. Files and images you attach are sent when you press Send.',
    'Allow public research, ordinary reads and creating new files in the workspace. Review edits and terminal commands.',
    'Also allow edits to ordinary workspace files and routine terminal checks. Complex or potentially destructive commands still need review.',
)
# Distinguish an automatic read from one the user explicitly approved.
AUTO = object()
PRIVATE_NAME = re.compile(
    r'(?:^|[._ -])(?:passw(?:or)?ds?|secrets?|credentials?|api[ _-]?keys?|private[ _-]?keys?|'
    r'access[ _-]?tokens?|tokens?|cookies?|keyrings?|wallet|id_(?:rsa|dsa|ecdsa|ed25519)|'
    r'bank[ _-]?statements?|tax[ _-]?returns?|medical|payroll)(?:[._ -]|$)|'
    r'\.(?:pem|p12|pfx|key|kdbx|keystore|gpg|asc|env)$',re.I)
SECRET = re.compile(
    r'-----BEGIN [A-Z ]*PRIVATE KEY-----|(?:authorization\s*:\s*)?bearer\s+[a-z0-9_.-]{8,}|'
    r'\b(?:sk-[a-z0-9_-]{16,}|gh[pousr]_[a-z0-9]{15,}|github_pat_[a-z0-9_]{16,}|AIza[\w-]{24,})|'
    r'(?:password|passwd|private[_ -]?key|api[_ -]?key|access[_ -]?token|secret|token|signature)'
    r'["\x27]?\s*[:=]\s*["\x27]?[^\s"\x27]{4,}',re.I)
# Closed set. Free-form shell, scripts, shell operators and arguments that name
# arbitrary files can bypass file permissions and must remain reviewable.
CHECK_COMMAND = re.compile(
    r'(?:pwd|date|uptime|whoami|id|hostname|nproc|arch|uname(?: -[asnrvmo]+)?|'
    r'(?:free|df)(?: -[hkm]+)?|ls(?: -[lhSt1r]+)?|(?:python3|git|bash|ls|gcc|node) --version|'
    r'echo [a-zA-Z0-9 .,_:-]{1,120})')


def sensitive_name(name):
    return name.startswith('.') or bool(PRIVATE_NAME.search(name))


def sensitive_text(text):
    return bool(SECRET.search(text))


def sensitive_inputs(bundle):
    return [i['name'] for i in bundle.inputs
            if sensitive_name(i['name']) or sensitive_text(i.get('text',''))]


def ordinary(path):
    """Check the selected path and any existing target before skipping review."""
    try:
        if not path.is_absolute() or path.resolve()!=path:
            return False
        if any(sensitive_name(part) for part in path.parts[1:]):
            return False
        if len(path.parts)<2 or path.parts[1] in ('etc','sys','proc','dev','boot','usr','var','run'):
            return False
        if path.is_file():
            return path.stat().st_nlink==1
        return path.is_dir() or (not path.exists() and path.parent.is_dir())
    except (OSError,RuntimeError,ValueError):
        return False


class Policy:
    """One request, with additional review before forwarding private results to the web."""
    def __init__(self,mode,workspace,settings,private=False):
        self.mode = mode
        self.workspace = workspace
        self.settings = settings
        self.private = private
        self.web_seen = False

    def automatic(self,task,direct,root):
        action = task['action']
        if self.mode not in ('balanced','autonomous'):
            return False
        if action in ('search','news','page'):
            self.web_seen = True
            value = unquote(task.get('url',task.get('query','')))
            if (self.private and not direct) or sensitive_text(value):
                return False
            return not re.search(r'[\r\n@]|/(?:home|root|Users)/|[a-zA-Z0-9_=-]{80,}',value)
        # Tool output from a local source can contain personal details even if it
        # has an ordinary name. Keep follow-on web requests subject to review.
        if action in ('read','list','find','info','attached','context','shell'):
            self.private = True
        if action in ('installed','latest','package_status','system_info'):
            return True
        if action=='shell':
            return bool(self.mode=='autonomous' and self.settings['shell'] and not self.web_seen
                        and ordinary(root) and CHECK_COMMAND.fullmatch(task['command']))
        if action=='attached':
            return not self.web_seen and ordinary(Path(task['preview']))
        if action not in ('read','list','find','info','create','mkdir','edit'):
            return False
        if self.web_seen and not direct:
            return False
        if action=='edit' and (self.mode!='autonomous' or not task['new'].strip()):
            return False
        if root!=self.workspace and not (direct and action=='list' and self.settings['local']):
            return False
        path = root/task['path']
        if not path.is_relative_to(root) or not ordinary(path):
            return False
        if action in ('create','edit') and (path.suffix.lower() in ('.desktop','.service','.timer','.socket')
                                           or sensitive_text(task.get('preview',task.get('content','')))):
            return False
        return True

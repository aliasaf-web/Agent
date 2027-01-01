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
# What a capability can do. A tool that is not classified here is privileged.
RISK = {
    'search':'network', 'news':'network', 'page':'network',
    'list':'read', 'find':'read', 'info':'read', 'read':'read', 'attached':'read',
    'system_info':'read', 'package_search':'read', 'package_status':'read',
    'previous_result':'read', 'context':'read', 'sensitive':'read',
    'mkdir':'write', 'create':'write', 'edit':'write', 'move':'write', 'copy':'write',
    'trash':'privileged', 'logs':'privileged', 'service_action':'privileged',
    'service_status':'read',
    'shell':'privileged', 'propose_install':'privileged', 'install':'privileged',
}
# Changing files that already exist is a different act from adding new ones.
FILE_OPS = ('move','copy','trash')
ADVICE_REASON = 'This request asked for advice, so a change needs review first.'
PRIVATE_NAME = re.compile(
    r'(?:^|[._ -])(?:passw(?:or)?ds?|secrets?|credentials?|api[ _-]?keys?|private[ _-]?keys?|'
    r'access[ _-]?tokens?|tokens?|cookies?(?![ _-]recipes?(?:[._ -]|$))|keyrings?|wallet|id_(?:rsa|dsa|ecdsa|ed25519)|'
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
    r'(?:pwd|date|uptime|nproc|arch|uname(?: -[srvmo]+)?|'
    r'free(?: -[hkm]+)?|(?:python3|git|bash|ls|gcc|node) --version|'
    r'echo [a-zA-Z0-9 .,_:-]{1,120})')


def sensitive_name(name):
    return name.startswith('.') or bool(PRIVATE_NAME.search(name))


def sensitive_text(text):
    return bool(SECRET.search(text))


def sensitive_inputs(bundle):
    return [i['name'] for i in bundle.inputs
            if sensitive_name(i['name']) or sensitive_text(i.get('text',''))]


def path_reason(path):
    try:
        if not path.is_absolute() or path.resolve()!=path:
            return 'This path uses a link or an indirect location.'
        if any(sensitive_name(part) for part in path.parts[1:]):
            return 'The path contains a hidden or potentially sensitive name.'
        if len(path.parts)<2 or path.parts[1] in ('etc','sys','proc','dev','boot','usr','var','run'):
            return 'This is a system location.'
        if path.is_file():
            return '' if path.stat().st_nlink==1 else 'This file has multiple hard links.'
        if path.is_dir() or (not path.exists() and path.parent.is_dir()):
            return ''
    except (OSError,RuntimeError,ValueError):
        pass
    return 'Agent could not verify this location as an ordinary file or folder.'


def ordinary(path):
    return not path_reason(path)


def risk(action):
    """Unknown or new actions are privileged until someone classifies them."""
    return RISK.get(action,'privileged')


class Policy:
    """One decision per action. An empty reason permits automatic execution."""
    def __init__(self,mode,workspace,settings,private=False,advice=False):
        self.mode = mode
        self.workspace = workspace
        self.settings = settings
        self.private = private
        # A request for advice raises the review bar. It never removes a tool.
        self.advice = advice
        self.web_seen = False

    def automatic(self,task,direct,root):
        return not self.reason(task,direct,root)

    def reason(self,task,direct,root):
        reason = self.basis(task,direct,root)
        if not self.advice or self.mode not in ('balanced','autonomous'):
            return reason
        if risk(task['action']) not in ('write','privileged'):
            return reason
        return reason or ADVICE_REASON

    def basis(self,task,direct,root):
        action = task['action']
        if self.mode not in ('balanced','autonomous'):
            return 'Ask always is selected in Tools and approvals.'
        if action in ('search','news','page'):
            self.web_seen = True
            value = unquote(task.get('url',task.get('query','')))
            if self.private and not direct:
                return 'This request also uses local data. Check what will go online.'
            if sensitive_text(value) or re.search(r'[\r\n@]|/(?:home|root|Users)/|[a-zA-Z0-9_=-]{80,}',value):
                return 'The web request may include private information.'
            return ''
        if action in ('read','list','find','info','attached','context','shell','package_search'):
            self.private = True
        if action in ('installed','latest','package_status','package_search','system_info',
                      'service_status'):
            return ''
        if action=='install':
            return 'Installing software changes your system.'
        if action=='context':
            return 'The previous result has been kept on this computer.'
        if action=='sensitive':
            return 'This result may contain a credential.'
        if self.web_seen and not direct:
            return 'This step would use local tools after reading external content.'
        if action=='shell':
            if self.mode!='autonomous' or not self.settings['shell']:
                return 'Your settings require review for terminal commands.'
            if not CHECK_COMMAND.fullmatch(task['command']) or sensitive_text(task['command']):
                return 'This command goes beyond the routine checks allowed automatically.'
            return path_reason(root)
        if action=='attached':
            return path_reason(Path(task['preview']))
        if action in FILE_OPS:
            if root!=self.workspace:
                return 'This folder is outside the selected workspace.'
            for key in ('path','to'):
                value = task.get(key)
                if not value:
                    continue
                path = root/value
                if not path.is_relative_to(root):
                    return 'This location is outside the selected workspace.'
                reason = path_reason(path)
                if reason:
                    return reason
            if action=='trash':
                return 'Recycling an item removes it from where it is now.'
            if action=='move' and self.mode!='autonomous':
                return 'Balanced mode asks before moving your files.'
            return ''
        if risk(action) not in ('read','write'):
            return 'This operation always needs review.'
        if action=='edit':
            if self.mode!='autonomous':
                return 'Balanced mode asks before changing an existing file.'
            if not task['new'].strip():
                return 'This change removes text.'
        if root!=self.workspace and not (direct and action=='list' and self.settings['local']):
            return 'This folder is outside the selected workspace.'
        path = root/task['path']
        if not path.is_relative_to(root):
            return 'This location is outside the selected workspace.'
        reason = path_reason(path)
        if reason:
            return reason
        if action in ('create','edit'):
            if path.suffix.lower() in ('.desktop','.service','.timer','.socket'):
                return 'This file can affect how applications or services start.'
            if sensitive_text(task.get('preview',task.get('content',''))):
                return 'This change may contain a credential.'
        return ''

"""Decide which operations can proceed without an additional user decision."""
from pathlib import Path
import re
from urllib.parse import unquote

import sandbox
import webpage

MODES = ('ask','balanced','autonomous')
LABELS = ('Ask always','Balanced','Autonomous')
DESCRIPTIONS = (
    'Review each tool request. Files and images you attach are sent when you press Send.',
    'Allow public research, ordinary reads and creating new files in the workspace. Review edits and terminal commands that change files.',
    'Also allow edits to ordinary workspace files and terminal commands that change files. Administrator commands and always-reviewed actions still ask.',
)
# Distinguish an automatic read from one the user explicitly approved.
AUTO = object()
# What a capability can do. A tool that is not classified here is privileged.
RISK = {
    'search':'network', 'page':'network',
    'list':'read', 'find':'read', 'info':'read', 'read':'read', 'attached':'read',
    'system_info':'read',
    'previous_result':'read', 'context':'read', 'sensitive':'read',
    'mkdir':'write', 'create':'write', 'edit':'write', 'move':'write', 'copy':'write',
    'trash':'privileged', 'logs':'privileged', 'service_action':'privileged',
    'service_status':'read',
    'shell':'privileged',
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
# Asking for root is the one shape we must recognise: it is never silent.
ADMIN = re.compile(r'\b(?:sudo|pkexec|doas)\b')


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


def changes(task):
    """True unless the model explicitly said this command only reads."""
    return str(task.get('write','')).strip().casefold() not in ('false','no','off','0','read')


def risk_of(task):
    """What this particular request can do, not what its tool could do."""
    action = task.get('action')
    if action=='shell':
        if ADMIN.search(str(task.get('command',''))):
            return 'privileged'
        return 'write' if changes(task) else 'read'
    return risk(action)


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
        if risk_of(task) not in ('write','privileged'):
            return reason
        return reason or ADVICE_REASON

    def basis(self,task,direct,root):
        action = task['action']
        if self.mode not in ('balanced','autonomous'):
            return 'Ask always is selected in Tools and approvals.'
        if action in ('search','page'):
            self.web_seen = True
            value = unquote(task.get('url',task.get('query','')))
            if action=='page' and webpage.local(task.get('url','')):
                return 'This address is on your own network or an insecure connection. Confirm the request.'
            if self.private and not direct:
                return 'This request also uses local data. Check what will go online.'
            if sensitive_text(value) or re.search(r'[\r\n@]|/(?:home|root|Users)/|[a-zA-Z0-9_=-]{80,}',value):
                return 'The web request may include private information.'
            return ''
        if action in ('read','list','find','info','attached','context','shell','package_search'):
            self.private = True
        if action in ('system_info','service_status'):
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
            command = str(task.get('command',''))
            if ADMIN.search(command):
                return 'An administrator command can change this computer, so it is always reviewed.'
            if not changes(task):
                if sandbox.enabled() and sandbox.readonly():
                    # Nothing is writable, so the kernel rules out a change here.
                    return ''
                return ('This command claims to read, but this computer cannot confine it,'
                        ' so it could still change files.')
            if not self.settings['shell']:
                return 'Terminal requests are turned off in Tools and approvals.'
            if self.mode!='autonomous':
                return 'This command can change files, so Balanced asks first.'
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

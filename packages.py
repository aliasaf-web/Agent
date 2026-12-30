"""User-requested Debian packages. No shell, model arguments or password collection."""
from dataclasses import dataclass
import re
import subprocess

APT = '/usr/bin/apt-get'
CACHE = '/usr/bin/apt-cache'
COMPARE = '/usr/bin/dpkg'
PKEXEC = '/usr/bin/pkexec'
DPKG = '/usr/bin/dpkg-query'
PACKAGE = re.compile(r'[a-z0-9][a-z0-9+.-]*[a-z0-9]')
ALIASES = {'chromium browser':'chromium', 'chromium web browser':'chromium',
           'firefox':'firefox-esr', 'firefox browser':'firefox-esr',
           'vlc media player':'vlc', 'vlc player':'vlc', 'gimp editor':'gimp'}
PREFIX = r"(?:(?:please|can you|could you|would you|i want you to) )*"
SUFFIX = r"(?: (?:on|in|to) (?:my |this |the )?(?:pc|computer|system|laptop|machine|debian(?: 13)?))?(?: for me)?(?: please)?"
HOW = r"(?:(?:tell|show|teach) me |explain )?how (?:do i |can i |should i |to |would i )?install "


def checked(name):
    if not PACKAGE.fullmatch(name) or len(name)>128 or name.endswith('.deb') or '..' in name:
        raise ValueError('Use one exact Debian repository package name.')
    return name


def version_question(prompt):
    """Recognise a question that needs the previous subject, never a new action."""
    text = ' '.join(prompt.casefold().replace('’',"'").split()).rstrip('?! .')
    text = re.sub('^'+PREFIX, '', text).removesuffix(' please')
    text = re.sub(r'^(?:and |so |tell me |check )+', '', text)
    text = text.replace('up-to-date','up to date').replace('most recent','latest')
    if re.fullmatch(
            r"(?:is (?:it|this|that)(?: version)? |do i have |am i (?:using|on) |"
            r"what(?:'s| is) |which is |its )?(?:the )?"
            r"(?:latest|newest|up to date|current)(?: (?:available )?version| one)?"
            r"|(?:are there|is there|for) (?:an? |any )?updates?(?: available)?(?: for it)?"
            r"|does it (?:have|need) an update",text):
        return 'latest'
    if re.fullmatch(
            r"(?:(?:what|which)(?:'s| is)? )?(?:the |its |my )?(?:installed |current )?version(?: number)?"
            r"(?: is (?:it|this|that|installed)| do i have(?: installed)?| am i (?:on|using|running))?"+SUFFIX,text):
        return 'installed'
    return None


def parse_request(prompt, previous=None):
    """Only complete user requests can enter the local installer."""
    text = ' '.join(prompt.casefold().replace('’',"'").split()).rstrip('?!')
    text = re.sub('^'+PREFIX,'',text)
    if text in ('/install','install','install a package','install a browser','install a program'):
        return dict(action='clarify')
    if text.startswith('/install '):
        return dict(action='install',package=checked(text[9:].strip()))
    text = text.removesuffix('.')
    if previous:
        followup = version_question(text)
        if followup:
            return dict(action=followup,package=checked(previous))
    # Explicit subjects take precedence. Leave general questions about other
    # software (e.g. the latest Debian release) to the normal chat/web route.
    for name in set(ALIASES) | set(ALIASES.values()) | ({previous} if previous else set()):
        if name not in text:
            continue
        subject = re.escape(name)
        if re.fullmatch(r"(?:what|which)(?:'s| is)? (?:the )?(?:installed )?version of "+
                        subject+r"(?: is installed| do i have)?|"+subject+r" version",text):
            return dict(action='installed',package=checked(ALIASES.get(name,name)))
        if re.fullmatch(r"is "+subject+r" (?:up[ -]to[ -]date|current|the latest(?: version)?)",text):
            return dict(action='latest',package=checked(ALIASES.get(name,name)))
    rules = [('instructions',HOW+r'(?:the )?(.+?)'+SUFFIX),
             ('installed',r'(?:check (?:whether|if) |is )(.+?)(?: is)?(?: already)? installed'+SUFFIX),
             ('install',r'install (?:the )?(?:package )?(.+?)'+SUFFIX)]
    for action,pattern in rules:
        match = re.fullmatch(pattern,text)
        if not match:
            continue
        name = match[1]
        if name in ('it','that','this'):
            if not previous:
                return dict(action='clarify')
            name = previous
        name = ALIASES.get(name,name)
        if not PACKAGE.fullmatch(name) or name.endswith('.deb'):
            return None
        return dict(action=action,package=checked(name))
    return None


def restored_package(log):
    """Rebuild the local topic from user requests only, including older snapshots."""
    previous = None
    for title,text in log:
        if title=='You':
            try:
                previous = (parse_request(text,previous) or {}).get('package')
            except ValueError:
                previous = None
    return previous


def instructions(package):
    name = checked(package)
    fence = chr(96)*3
    return (f'If {name} is in your Debian repositories, run this in Terminal:\n\n{fence}bash\n'
            f'sudo apt update\nsudo apt install {name}\n{fence}\n\n'
            f'Or ask me to install {name} and review the changes here.')


def command(args, timeout=30):
    result = subprocess.run(args,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT,encoding='utf-8',errors='replace',
                            cwd='/',timeout=timeout,
                            env={'LC_ALL':'C','PATH':'/usr/sbin:/usr/bin:/sbin:/bin'})
    return result.returncode,result.stdout.strip()


def version(package):
    code,out = command([DPKG,'-W',r'-f=${Status}\t${Version}',checked(package)])
    if code==1 and 'no packages found matching' in out:
        return None
    status,tab,installed = out.partition('\t')
    if code or not tab:
        raise ValueError('Could not read Debian package status. '+out[-300:])
    if status.endswith(' ok installed'):
        return installed
    if status.endswith((' ok config-files',' ok not-installed')):
        return None
    raise ValueError(f'{package} is in an incomplete state ({status}). Check the package manager.')


def status(package, latest=False):
    """Compare against the configured APT candidate without updating or installing."""
    current = version(package)
    if not current:
        return f'{package} is not installed.'
    installed = f'{package} {current} is installed.'
    if not latest:
        return installed
    unknown = installed+' I couldn’t verify updates from your local APT lists.'
    try:
        code,out = command([CACHE,'policy',package])
        candidates = re.findall(r'^\s*Candidate: ([0-9][a-zA-Z0-9.+:~_-]*)\s*$',out,re.M)
        # An installed package also appears as its own candidate when the
        # repository lists are missing. Require a repository entry as well.
        if code or len(candidates)!=1 or not re.search(r'^\s*-?\d+\s+.+ Packages\s*$',out,re.M):
            return unknown
        candidate = candidates[0]
        if current!=candidate:
            code,_ = command([COMPARE,'--compare-versions',current,'lt',candidate])
            if code==0:
                return installed+f' Your local APT lists offer an update to {candidate}.'
            if code!=1:
                return unknown
            return installed+f' The local APT candidate ({candidate}) is no newer.'
        return installed+' Your local APT lists show no newer version for this package.'
    except (OSError,subprocess.TimeoutExpired):
        return unknown


@dataclass(frozen=True)
class Plan:
    package: str
    version: str
    changes: tuple

    def preview(self):
        return f'{self.package} {self.version}\n\nAPT plans these changes:\n'+'\n'.join(self.changes)


def prepare(package):
    name = checked(package)
    current = version(name)
    if current:
        return f'{name} {current} is already installed.'
    code,out = command([APT,'--simulate','--no-remove','install',name])
    if code:
        raise ValueError(f'Cannot install {name}. '+out[-600:])
    proposed = []
    candidate = ''
    for line in out.splitlines():
        if line.startswith(('Remv ','Purg ')):
            raise ValueError('The installation would remove other packages. No changes made.')
        if not line.startswith('Inst '):
            continue
        proposed.append(line[5:])
        match = re.match(r'Inst (\S+) (?:\[[^\]]+\] )?\((\S+)',line)
        if match and match[1]==name:
            candidate = match[2]
    if not re.fullmatch(r'[a-zA-Z0-9.+:~_-]+',candidate):
        raise ValueError(f'No exact APT candidate for {name}. Check the package name and package lists.')
    return Plan(name,candidate,tuple(proposed))


def install(package, approve, stop):
    plan = prepare(package)
    if isinstance(plan,str):
        return plan
    if stop.is_set() or not approve(dict(action='install',package=plan.package,preview=plan.preview())) or stop.is_set():
        return 'Installation cancelled.'
    # Never interrupt dpkg mid-transaction. Only this fixed APT operation uses polkit.
    args = [PKEXEC,'--disable-internal-agent',APT,'--assume-yes','--no-remove',
            'install',plan.package+'='+plan.version]
    code,out = command(args,timeout=None)
    if code==126:
        return 'Installation cancelled at the authentication dialog.'
    if code==127:
        return 'Administrator approval unavailable or denied. Check your desktop authentication agent.'
    if code:
        return f'APT failed (exit {code}). '+out[-600:]
    installed = version(plan.package)
    if installed != plan.version:
        return f'APT finished, but I could not verify {plan.package} {plan.version}.'
    return f'Installed and verified {plan.package} {installed}.'

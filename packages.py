"""Local repository discovery, proposals and a separate user-approved installer."""
from dataclasses import dataclass
import re
import subprocess
import software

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
# Capabilities that only exist with a supported package manager.
TOOLS = ('package_search','package_status','propose_install')


def checked(name):
    if not PACKAGE.fullmatch(name) or len(name)>128 or name.endswith('.deb') or '..' in name:
        raise ValueError('Use one exact repository package name.')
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


def refers_to_choice(prompt):
    text = re.sub('^'+PREFIX,'',' '.join(prompt.casefold().split()).strip(' .!?'))
    return bool(re.fullmatch(r'install (?:it|that|this)'+SUFFIX,text))


def parse_request(prompt, previous=None):
    """Only complete user requests can enter the local installer."""
    text = ' '.join(prompt.casefold().replace('’',"'").split()).rstrip('?!')
    text = re.sub('^'+PREFIX,'',text)
    if text in ('/install','install','install a package','install a program'):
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
    if not software.available():
        return software.unsupported()+' Ask me to check its version once it is installed.'
    fence = chr(96)*3
    return (f'If {name} is in your configured repositories, run this in Terminal:\n\n{fence}bash\n'
            f'sudo apt update\nsudo apt install {name}\n{fence}\n\n'
            f'Or ask me to install {name} and review the changes here.')


def command(args, timeout=30):
    # Every local software operation passes this choke point, so an unsupported
    # system can never be treated as if it had the manager this code knows.
    if not software.available():
        raise ValueError(software.unsupported())
    result = subprocess.run(args,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT,encoding='utf-8',errors='replace',
                            cwd='/',timeout=timeout,
                            env={'LC_ALL':'C','PATH':'/usr/sbin:/usr/bin:/sbin:/bin'})
    return result.returncode,result.stdout.strip()


def version(package):
    code,out = command([DPKG,'-W',r'-f=${Status}\t${Version}',checked(package)])
    if code==1 and 'no packages found matching' in out:
        return None
    # An absent package can have an empty Version. command() strips its trailing
    # tab, so require a version only when dpkg reports an installed package.
    row = re.fullmatch(r'(?:unknown|install|hold|deinstall|purge) (ok|reinstreq) '
                       r'([a-z-]+)(?:\t(\S*))?',out)
    if code or not row:
        raise ValueError('Could not read Debian package status. '+out[-300:])
    flag,state,installed = row.groups()
    if flag=='ok' and state in ('config-files','not-installed'):
        return None
    if flag=='ok' and state=='installed' and installed:
        return installed
    status = out.partition('\t')[0]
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


# Search only literal words. Never pass a model's options or regular expression to APT.
_FILLER = set("""a an the on in to for this my some can could please me you it that one
computer pc laptop system machine want need like would and or with find choose pick select get
install installed recommend application software app program package best good tool tools file files""".split())


def keywords(text):
    words = re.findall(r'[a-z0-9]{2,36}',text.casefold())
    return list(dict.fromkeys(w for w in words if w not in _FILLER))[:8]


def search(query):
    terms = keywords(query)
    if not terms:
        return 'Use a specific application name or a short description.'
    # A request may use a verb where the package synopsis uses a noun.
    stems = {t[:-3] if len(t)>=7 and t.endswith('ing') else t for t in terms}
    code,out = command([CACHE,'search','--','|'.join(sorted(stems))])
    if code:
        raise ValueError('Local package descriptions are unavailable.')
    hits = {}
    for line in out.splitlines():
        name,sep,summary = line.partition(' - ')
        if not sep or not PACKAGE.fullmatch(name) or not summary:
            continue
        words = set(re.findall('[a-z0-9]+',line.casefold()))
        score = sum(t in words or len(t)>=4 and any(w.startswith(t) for w in words)
                    for t in stems)
        if score:
            extra = name.endswith(('-dev','-doc','-data','-plugins','-common','-dbg'))
            exact = len(words.intersection(stems))
            hits[name] = (-score,-exact,extra,name not in terms,len(summary),line[:220])
    if not hits:
        return 'No matching package descriptions. Try broader terms or check a known package.'
    ranked = sorted(hits.values())
    minimum = min(2,-ranked[0][0])
    return '\n'.join(row[-1] for row in ranked[:16] if -row[0]>=minimum)


@dataclass(frozen=True)
class Proposal:
    """A prepared choice. Only the UI can take it to the approval step."""
    package: str
    plan: Plan | str
    reason: str
    description: str


def propose(package,reason):
    name = checked(package)
    if not reason.strip() or not reason.isprintable() or len(reason)>280:
        raise ValueError('Give one short, plain-text reason for the choice.')
    try:
        plan = prepare(name)
        description = ''
        if isinstance(plan,Plan):
            code,out = command([CACHE,'--no-all-versions','show',name])
            fields = dict(re.findall(r'^(Package|Version|Description): (.+)$',out,re.M))
            if code or fields.get('Package')!=name or fields.get('Version')!=plan.version:
                raise ValueError('No matching package record.')
            description = fields.get('Description','')[:240]
    except (ValueError,OSError,subprocess.TimeoutExpired):
        # APT diagnostics and private repository addresses must stay on the device.
        raise ValueError('No verified install plan for '+name+'. Check local candidates or choose another package.') from None
    return Proposal(name,plan,reason.strip(),description)


def install(package,approve,stop):
    if isinstance(package,Proposal):
        plan = package.plan
        details = ('Repository description · '+package.description+'\n\n' if package.description else '')
        details += 'Agent suggests '+package.package+' — '+package.reason+'\n\n'
    else:
        plan = prepare(package)
        details = ''
    if isinstance(plan,str):
        return plan
    if stop.is_set():
        return 'Installation cancelled.'
    decision = approve(dict(action='install',package=plan.package,preview=details+plan.preview()))
    if decision is not True or stop.is_set():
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

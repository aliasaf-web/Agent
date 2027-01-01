"""Look at a service, and change one only with the user's authorisation."""
import re
import shutil
import subprocess

import facts

UNIT = re.compile(r'[A-Za-z0-9][A-Za-z0-9@._:-]{0,120}')
CHANGES = ('start','stop','restart')
# Capabilities that only exist where the probed init is systemd.
TOOLS = ('service_status','service_action')
VERBS = {'start':'Started','stop':'Stopped','restart':'Restarted'}
PKEXEC = '/usr/bin/pkexec'
TIMEOUT = 20
PROBE = 5
SHOWN = 4000


_PROBE = {}
STATES = ('running','degraded','starting','initializing','maintenance','stopping')


def reset():
    _PROBE.clear()


def systemctl():
    try:
        return shutil.which('systemctl') or ''
    except OSError:
        return ''


def reachable():
    """systemd can be installed and still not be the init that answers here."""
    try:
        code,out = run([systemctl(),'--no-pager','--quiet','is-system-running'],timeout=PROBE)
    except (OSError,subprocess.SubprocessError):
        return False
    return out.strip() in STATES or code==0


def available():
    """Only where the probed init really is systemd, with a manager we can reach."""
    if 'ok' not in _PROBE:
        _PROBE['ok'] = bool(systemctl()) and facts.init()=='systemd' and reachable()
    return _PROBE['ok']


def checked(name):
    unit = str(name).strip()
    if not UNIT.fullmatch(unit):
        raise ValueError('Use one service name such as NetworkManager or sshd.service.')
    return unit


def run(args,timeout=TIMEOUT):
    result = subprocess.run(args,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT,encoding='utf-8',errors='replace',
                            cwd='/',timeout=timeout,
                            env={'LC_ALL':'C','PATH':'/usr/bin:/bin:/usr/sbin:/sbin'})
    return result.returncode,(result.stdout or '').strip()


def _status(unit):
    try:
        return run([systemctl(),'--no-pager','--full','status',unit])
    except subprocess.TimeoutExpired:
        raise ValueError('The service manager did not answer in time.') from None


def active(line):
    return ' '.join(line.split()[1:])[:120]


def status(name):
    unit = checked(name)
    code,out = _status(unit)
    if code in (0,3) and out:
        return out[:SHOWN]
    if code==4 or 'could not be found' in out.casefold() or 'not found' in out.casefold():
        return f'No service called {unit} is installed on this computer.'
    raise ValueError('The service manager refused the request. '+(out[-300:] or 'No detail was given.'))


def describe(name):
    """One short line for the review dialog, before anything is changed."""
    unit = checked(name)
    try:
        code,out = run([systemctl(),'--no-pager','status',unit])
    except (OSError,subprocess.SubprocessError):
        return unit
    for line in out.splitlines():
        if line.strip().startswith('Active:'):
            return unit+' · '+active(line)
    return unit


def control(name,change):
    """The caller has already obtained the user's approval for this change."""
    unit = checked(name)
    if change not in CHANGES:
        raise ValueError('Use start, stop or restart.')
    tool = systemctl()
    if not tool:
        raise ValueError('This computer does not provide systemctl.')
    try:
        code,out = run([PKEXEC,'--disable-internal-agent',tool,change,unit],timeout=None)
    except (OSError,subprocess.SubprocessError):
        raise ValueError('The service manager could not be started.') from None
    if code==126:
        return f'{change.title()} cancelled at the authentication dialog.'
    if code==127:
        raise ValueError('Administrator approval unavailable or denied. Check your desktop authentication agent.')
    if code:
        raise ValueError(f'The service manager refused the change (exit {code}). '+out[-400:])
    try:
        state = describe(unit)
    except (OSError,ValueError):
        state = unit
    return f'{VERBS[change]} {unit}. Now {state}'

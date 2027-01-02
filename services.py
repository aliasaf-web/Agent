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
# Checking or changing a service waits as long as the machine needs. Only the
# probe that decides whether a manager answers here is bounded.
PROBE = 5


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


# Other init systems answer through their own program. Probed, never assumed.
BACKENDS = (('rc-service','openrc'),('sv','runit'),('service','sysv'))
CONTROL = {'systemd':('start','stop','restart')}


def backend():
    """Which program on this machine can answer about services."""
    if 'backend' not in _PROBE:
        found = ''
        if systemctl() and facts.init()=='systemd' and reachable():
            found = 'systemd'
        else:
            for program,kind in BACKENDS:
                if shutil.which(program):
                    found = kind
                    break
        _PROBE['backend'] = found
    return _PROBE['backend']


def available():
    """Where some service manager here can actually answer."""
    return bool(backend())


def command(unit,change=None):
    """The exact program and arguments for one service, in this machine's dialect."""
    kind = backend()
    if kind=='systemd':
        return [systemctl()]+(['--no-pager','--full'] if change is None else [])+(
            ['status',unit] if change is None else [change,unit])
    if kind=='openrc':
        return [shutil.which('rc-service'),unit,'status' if change is None else change]
    if kind=='runit':
        return [shutil.which('sv'),'status' if change is None else change,unit]
    if kind=='sysv':
        return [shutil.which('service'),unit,'status' if change is None else change]
    raise ValueError('This computer does not provide a service manager Agent can use.')


def checked(name):
    unit = str(name).strip()
    if not UNIT.fullmatch(unit):
        raise ValueError('Use one service name such as NetworkManager or sshd.service.')
    return unit


def run(args,timeout=None):
    result = subprocess.run(args,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT,encoding='utf-8',errors='replace',
                            cwd='/',timeout=timeout,
                            env={'LC_ALL':'C','PATH':'/usr/bin:/bin:/usr/sbin:/sbin'})
    return result.returncode,(result.stdout or '').strip()


def active(line):
    return ' '.join(line.split()[1:])[:120]


def _status_of(unit):
    try:
        return run(command(unit))
    except subprocess.TimeoutExpired:
        raise ValueError('The service manager did not answer in time.') from None


def status(name):
    unit = checked(name)
    code,out = _status_of(unit)
    if code in (0,3) and out:
        return out
    if code==4 or 'could not be found' in out.casefold() or 'not found' in out.casefold():
        return f'No service called {unit} is installed on this computer.'
    raise ValueError('The service manager refused the request. '+(out[-300:] or 'No detail was given.'))


def describe(name):
    """One short line for the review dialog, before anything is changed."""
    unit = checked(name)
    try:
        code,out = run(command(unit))
    except (OSError,subprocess.SubprocessError):
        return unit
    for line in out.splitlines():
        if line.strip().startswith('Active:'):
            return unit+' · '+active(line)
    if backend()!='systemd' and out:
        return unit+' · '+('active' if code==0 else 'inactive' if code==3 else 'unknown')+' · '+out.splitlines()[0]
    return unit


def preview(name,change):
    if change not in CHANGES:
        raise ValueError('Choose a supported service action.')
    return f'{change.title()} {checked(name)} · {backend()}\nCurrent state · {describe(name)}'


def control(name,change):
    """The caller has already obtained the user's approval for this change."""
    unit = checked(name)
    if change not in CHANGES:
        raise ValueError('Use start, stop or restart.')
    try:
        args = command(unit,change)
        code,out = run([PKEXEC,'--disable-internal-agent']+args,timeout=None)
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
    detail = state.partition(' · ')[2]
    observed = detail.split()[0] if detail else ''
    wanted = 'inactive' if change=='stop' else 'active'
    if observed!=wanted:
        raise ValueError(f'{change.title()} command returned success. Requested state unverified. Observed {state}.')
    return f'{VERBS[change]} {unit}. Now {state}'

"""Choose the local software manager from probed facts. Only APT is implemented."""
import facts

LABELS = {'apt':'APT','dnf':'DNF','yum':'YUM','zypper':'zypper','pacman':'pacman','apk':'apk',
          'xbps-install':'XBPS','eopkg':'eopkg'}
# What the app can do with a manager, so wording and gating stay honest.
CAPABILITIES = {'apt': dict(search=True,status=True,plan=True,simulate=True,install=True,
                            verify=True,version_pin=True,no_remove=True,elevation='pkexec')}
IMPLEMENTED = tuple(CAPABILITIES)


def manager(info=None):
    """The implemented manager present on this system, or None."""
    info = info or facts.probe()
    for name in info['managers']:
        if name in IMPLEMENTED:
            return name
    return None


def detected(info=None):
    info = info or facts.probe()
    return list(info['managers'])


def available(info=None):
    return manager(info) is not None


def capabilities(info=None):
    return dict(CAPABILITIES.get(manager(info),{}))


def label(info=None):
    name = manager(info)
    if not name:
        found = detected(info)
        name = found[0] if found else ''
    return LABELS.get(name,name)


def unsupported(info=None):
    """Explain the gap without pretending another system is this one."""
    info = info or facts.probe()
    found = detected(info)
    seen = ', '.join(LABELS.get(name,name) for name in found) if found else 'no package manager'
    return (f'Agent cannot install software on this system yet. It supports '
            f'{", ".join(LABELS[name] for name in IMPLEMENTED)} and found {seen}. '
            'Install the program with your normal package manager, then ask me about the version.')

"""Probe the running system. No distribution, manager or desktop is assumed."""
import os
import platform
import shutil
from pathlib import Path

# Identification only. Behaviour is chosen from what is actually present.
FAMILIES = {
    'debian': ('debian','ubuntu','linuxmint','pop','raspbian','kali','elementary','zorin','devuan','mx','neon'),
    'fedora': ('fedora','rhel','centos','rocky','almalinux','ol','nobara','amzn'),
    'arch': ('arch','manjaro','endeavouros','garuda','artix','cachyos','arcolinux'),
    'suse': ('suse','sles','sled','opensuse','opensuse-leap','opensuse-tumbleweed','opensuse-microos'),
    'alpine': ('alpine','postmarketos'),
    'gentoo': ('gentoo','funtoo'),
}
# Binaries that must all exist before a manager is named. Identification only:
# a manager missing from here is still usable through the shell.
MANAGERS = (('apt',('apt-get','apt-cache','dpkg-query','dpkg')),
            ('dnf',('dnf',)),
            ('yum',('yum',)),
            ('zypper',('zypper',)),
            ('pacman',('pacman',)),
            ('apk',('apk',)),
            ('xbps-install',('xbps-install',)),
            ('eopkg',('eopkg',)),
            ('nix',('nix-env',)),
            ('nix profile',('nix',)),
            ('guix',('guix',)),
            ('portage',('emerge',)),
            ('flatpak',('flatpak',)),
            ('snap',('snap',)),
            ('homebrew',('brew',)),
            ('pkg',('pkg',)))
UNKNOWN = 'unknown'


def parse_release(text):
    """Read os-release style key=value text without trusting any single field."""
    fields = {}
    for line in text.splitlines():
        key,sep,value = line.partition('=')
        if not sep or not key.strip() or key.strip().startswith('#'):
            continue
        fields[key.strip()] = value.strip().strip('\'"')
    ident = fields.get('ID','').casefold().strip()
    like = tuple(fields.get('ID_LIKE','').casefold().split())
    return dict(id=ident, like=like, family=family_of(ident,like),
                name=fields.get('PRETTY_NAME') or fields.get('NAME') or ident or UNKNOWN,
                version=fields.get('VERSION_ID','') or fields.get('VERSION',''))


def family_of(ident, like=()):
    for candidate in (ident,)+tuple(like):
        if not candidate:
            continue
        for family,members in FAMILIES.items():
            if candidate in members:
                return family
    return ''


def release():
    """Use the standard parser when it exists, then fall back to the files."""
    getter = getattr(platform,'freedesktop_os_release',None)
    if getter:
        try:
            fields = getter()
            if isinstance(fields,dict) and fields:
                lines = '\n'.join(f'{k}={v}' for k,v in fields.items()
                                  if isinstance(v,str) and '\n' not in v)
                parsed = parse_release(lines)
                if parsed['name']!=UNKNOWN or parsed['id']:
                    return parsed
        except OSError:
            pass
    for path in (Path('/etc/os-release'),Path('/usr/lib/os-release')):
        try:
            return parse_release(path.read_text(encoding='utf8',errors='replace'))
        except OSError:
            continue
    return parse_release('')


def managers():
    """Managers whose complete command set is present, in a stable order."""
    found = []
    for name,binaries in MANAGERS:
        try:
            if all(shutil.which(binary) for binary in binaries):
                found.append(name)
        except OSError:
            continue
    return found


def elevation():
    try:
        return 'pkexec' if shutil.which('pkexec') else ''
    except OSError:
        return ''


def session():
    desktop = os.environ.get('XDG_CURRENT_DESKTOP','').split(':')[0].strip()
    return dict(type=os.environ.get('XDG_SESSION_TYPE','').casefold() or '',
                desktop=desktop,
                graphical=bool(os.environ.get('WAYLAND_DISPLAY') or os.environ.get('DISPLAY')))


def init():
    try:
        return 'systemd' if Path('/run/systemd/system').is_dir() else ''
    except OSError:
        return ''


def container():
    for path in (Path('/.dockerenv'),Path('/run/.containerenv')):
        try:
            if path.exists():
                return 'container'
        except OSError:
            continue
    return 'container' if os.environ.get('container') else ''


def locale():
    return (os.environ.get('LC_ALL') or os.environ.get('LC_MESSAGES') or
            os.environ.get('LANG') or '').split('.')[0].strip()


def probe():
    """Collect facts once per call. Cheap, read-only and never raises."""
    system = release()
    try:
        machine = platform.machine() or ''
    except OSError:
        machine = ''
    return dict(system=system, arch=machine, platform=platform.system() or '',
                managers=managers(), elevation=elevation(), session=session(),
                init=init(), container=container(), locale=locale())


def summary(info=None):
    """One line for the model. States only what was observed."""
    info = info or probe()
    system = info['system']
    name = system['name']
    if system['version'] and system['version'] not in name:
        name += ' '+system['version']
    parts = [name]
    if info['arch']:
        parts.append(info['arch'])
    parts.append('package manager: '+', '.join(info['managers']) if info['managers']
                 else 'package manager: not identified here, probe with command -v')
    if info['session']['desktop'] or info['session']['type']:
        parts.append('desktop: '+' '.join(
            value for value in (info['session']['desktop'],info['session']['type']) if value))
    return ' · '.join(parts)


def describe(info=None):
    """Tool result for system_info. Every unverified field says unknown."""
    info = info or probe()
    session = info['session']
    lines = [info['system']['name']+' · '+(info['arch'] or UNKNOWN),
             'Distribution family: '+(info['system']['family'] or UNKNOWN)+
             ' · id: '+(info['system']['id'] or UNKNOWN),
             'Package managers: '+', '.join(info['managers']) if info['managers']
             else 'Package managers: none of the known ones, probe with command -v for others',
             'Elevation: '+(info['elevation'] or 'none detected')+
             ' · init: '+(info['init'] or UNKNOWN)+
             ' · container: '+(info['container'] or 'no')]
    desktop = ' '.join(value for value in (session['desktop'],session['type']) if value)
    lines.append('Desktop: '+(desktop or UNKNOWN)+' · locale: '+(info['locale'] or UNKNOWN))
    return '\n'.join(lines)

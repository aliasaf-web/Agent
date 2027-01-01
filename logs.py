"""Read the local system log. The source is probed, never assumed."""
import os
from pathlib import Path
import shutil
import subprocess

# Any of these is read when no journal answers. Only plain text is ever opened.
# The last resort is the kernel ring buffer, which needs no file at all.
TEXT = ('/var/log/syslog','/var/log/messages','/var/log/daemon.log','/var/log/kern.log',
        '/var/log/system.log','/var/log/current','/var/log/everything/current',
        '/var/log/nginx/error.log')
LINES = 200
SHOWN = 120
TAIL = 262_144
TIMEOUT = 20
PROBE = 5
WORDS = 8
LINE = 1000
RESULT = 20_000


_PROBE = {}


def reset():
    _PROBE.clear()


def journal():
    try:
        return shutil.which('journalctl') or ''
    except OSError:
        return ''


def journal_ok():
    """A journal that exists but cannot be read is not a capability."""
    if 'ok' not in _PROBE:
        _PROBE['ok'] = False
        binary = journal()
        if binary:
            try:
                result = subprocess.run([binary,'--no-pager','--quiet','--lines=1'],
                                        stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,
                                        stderr=subprocess.DEVNULL,cwd='/',timeout=PROBE,
                                        env={'LC_ALL':'C','PATH':'/usr/bin:/bin'})
                _PROBE['ok'] = result.returncode==0
            except (OSError,subprocess.SubprocessError):
                _PROBE['ok'] = False
    return _PROBE['ok']


def texts():
    found = []
    for name in TEXT:
        try:
            path = Path(name)
            if path.is_file() and os.access(path,os.R_OK):
                found.append(path)
        except OSError:
            continue
    return found


def dmesg():
    try:
        return shutil.which('dmesg') or ''
    except OSError:
        return ''


def source():
    """What would answer here, so the app can decide whether to offer the tool."""
    if journal_ok():
        return 'system journal'
    found = texts()
    if found:
        return f'{found[0].name} log'
    return 'kernel ring buffer' if dmesg() else ''


def available():
    return bool(source())


def terms(query):
    """Plain words only. The model cannot hand this code a pattern."""
    words = []
    for word in str(query).split():
        word = ''.join(char for char in word if char.isprintable())[:64]
        if not word:
            continue
        words.append(word.casefold())
        if len(words)==WORDS:
            break
    return words


def _journal():
    try:
        result = subprocess.run([journal(),'--no-pager','--quiet','--lines='+str(LINES),
                                 '--output=short-iso'],
                                stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,
                                stderr=subprocess.DEVNULL,encoding='utf-8',errors='replace',
                                cwd='/',timeout=TIMEOUT,env={'LC_ALL':'C','PATH':'/usr/bin:/bin'})
    except (OSError,subprocess.SubprocessError):
        return '',''
    if result.returncode or not (result.stdout or '').strip():
        return '',''
    return result.stdout,'system journal'


def _dmesg():
    """The kernel ring buffer answers on a machine with no log file at all."""
    binary = dmesg()
    if not binary:
        return '',''
    try:
        result = subprocess.run([binary,'--color=never'],stdin=subprocess.DEVNULL,
                                stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,
                                encoding='utf-8',errors='replace',cwd='/',timeout=TIMEOUT,
                                env={'LC_ALL':'C','PATH':'/usr/bin:/bin:/sbin'})
    except (OSError,subprocess.SubprocessError):
        return '',''
    if result.returncode or not (result.stdout or '').strip():
        return '',''
    return result.stdout,'kernel ring buffer'


def _text():
    for path in texts():
        try:
            with path.open('rb') as f:
                f.seek(0,os.SEEK_END)
                total = f.tell()
                f.seek(max(0,total-TAIL))
                raw = f.read(TAIL)
        except OSError:
            continue
        text = raw.decode('utf-8',errors='replace')
        if total>TAIL:
            text = text.partition('\n')[2]
        return text,f'{path.name} log'
    return _dmesg()


def read(query,stop=None):
    words = terms(query)
    body,label = _journal() if journal_ok() else ('','')
    if stop is not None and stop.is_set():
        return 'Stopped'
    if not body:
        body,label = _text()
    lines = [line.rstrip() for line in body.splitlines() if line.strip()]
    if not lines:
        raise ValueError('No readable system log was found on this computer.')
    matched = [line[:LINE] for line in lines if all(word in line.casefold() for word in words)]
    if not matched:
        if not words:
            raise ValueError('The system log has no recent entries.')
        return (f'No entry in the last {len(lines)} lines of the {label} mentions '+
                ', '.join(f'“{word}”' for word in words)+'.')
    head = f'The {label}: {len(matched)} of the last {len(lines)} entries'
    head += (f' match “{str(query).strip()[:80]}”.' if words else '.')
    return (head+'\n'+'\n'.join(matched[-SHOWN:]))[:RESULT]

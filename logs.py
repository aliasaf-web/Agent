"""Read the local system log. The source is probed, never assumed."""
import os
from pathlib import Path
import shutil
import subprocess

# A user can choose a plain log on machines without a journal.
TEXT = tuple(filter(None,os.environ.get('AGENT_LOG_FILES','').split(os.pathsep)))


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
                                        stderr=subprocess.DEVNULL,cwd='/',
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
        word = ''.join(char for char in word if char.isprintable())
        if not word:
            continue
        words.append(word.casefold())
    return words


def _journal(count=None):
    try:
        result = subprocess.run([journal(),'--no-pager','--quiet','--output=short-iso']+
                              ([f'--lines={count}'] if count else []),
                                stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,
                                stderr=subprocess.DEVNULL,encoding='utf-8',errors='replace',
                                cwd='/',env={'LC_ALL':'C','PATH':'/usr/bin:/bin'})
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
                                encoding='utf-8',errors='replace',cwd='/',
                                env={'LC_ALL':'C','PATH':'/usr/bin:/bin:/sbin'})
    except (OSError,subprocess.SubprocessError):
        return '',''
    if result.returncode or not (result.stdout or '').strip():
        return '',''
    return result.stdout,'kernel ring buffer'


def _text(count=None):
    for path in texts():
        try:
            from collections import deque
            with path.open(encoding='utf-8',errors='replace') as stream:
                text = ''.join(deque(stream,maxlen=count)) if count else stream.read()
        except OSError:
            continue
        return text,f'{path.name} log'
    return _dmesg()


def scope(query,count=''):
    if not count:
        return None
    if count=='all':
        return None
    if count.isdecimal() and int(count)>0:
        return int(count)
    raise ValueError('Use a positive entry count or all.')


def read(query,stop=None,count=''):
    count = scope(query,count)
    if stop is not None and stop.is_set():
        return 'Stopped'
    words = terms(query)
    body,label = _journal(count) if journal_ok() else ('','')
    if stop is not None and stop.is_set():
        return 'Stopped'
    if not body:
        body,label = _text(count)
    lines = [line.rstrip() for line in body.splitlines() if line.strip()]
    if count:
        lines = lines[-count:]
    if not lines:
        raise ValueError('No readable system log was found on this computer.')
    matched = [line for line in lines if all(word in line.casefold() for word in words)]
    if not matched:
        if not words:
            raise ValueError('The system log has no recent entries.')
        return (f'No entry in the {len(lines)} lines of the {label} mentions '+
                ', '.join(f'“{word}”' for word in words)+'.')
    head = f'The {label}: {len(matched)} of the {len(lines)} entries'
    head += (f' match “{str(query).strip()[:80]}”.' if words else '.')
    return head+'\n'+'\n'.join(matched)

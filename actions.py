"""Direct requests run without model access or shell commands."""
from datetime import datetime
from pathlib import Path
import os

def single_input_tools():
    import toolkit
    return [name for name,fields in toolkit.FIELDS.items()
            if fields and fields <= {'path','query'} and toolkit.ACCESS[name]!='privileged']


def aliases(text):
    mapping = {}
    for part in text.split(','):
        if not part.strip():
            continue
        alias,_,tool = part.strip().partition('=')
        alias = alias.strip().lstrip('/')
        tool = tool.strip()
        if not alias or any(c.isspace() for c in alias) or tool not in single_input_tools():
            raise ValueError('Choose an alias and one of these tools · '+', '.join(single_input_tools()))
        mapping[alias] = tool
    return mapping


def direct(prompt, *, connected=False, quick_web=False, shortcuts=None):
    """Expand only an explicit user shortcut. No language parsing or built-in aliases."""
    import toolkit
    token,_,argument = prompt.partition(' ')
    if not token.startswith('/') or not shortcuts:
        return None
    name = shortcuts.get(token[1:])
    if name not in single_input_tools():
        return None
    fields = toolkit.FIELDS[name]
    if connected and not (quick_web and fields=={'query'}):
        return None
    if not argument.strip():
        raise ValueError('Supply a path or query for this shortcut.')
    task = dict(action=name)
    if 'path' in fields:
        task['path'] = '.' if 'query' in fields else argument.strip() or '.'
    if 'query' in fields:
        task['query'] = argument.strip()
    return toolkit.validate(task)


def target(task, root, places):
    """Switch roots only for an explicitly named personal folder in a direct request."""
    name = task.get('path','').removeprefix('~/').rstrip('/').casefold()
    if task['action'] in ('list','info') and name in places:
        return dict(action=task['action'],path='.'), places[name]
    return task, root


def local_folder(task,root):
    path = (root/task['path']).resolve()
    if not path.is_relative_to(root):
        raise ValueError('Choose the folder as your workspace first.')
    return path


def listing(path):
    entries = list(path.iterdir())
    lines = []
    for p in sorted(entries,key=lambda p:p.name.casefold()):
        try:
            kind = 'Link' if p.is_symlink() else ('Folder' if p.is_dir() else size(p.stat().st_size))
        except OSError:
            kind = 'Unavailable'
        lines.append(f'{p.name}   ·   {kind}')
    return '\n'.join(lines) or '(empty folder)'


def size(n):
    for unit in ('B','KiB','MiB','GiB','TiB'):
        if n<1024 or unit=='TiB':
            return f'{n:g} {unit}'
        n /= 1024


def find(path,query,stop,exclude=None):
    if not path.is_dir() or not query.strip():
        raise ValueError('Choose a folder and a non-empty filename fragment.')
    matches = []
    needle = query.casefold()
    extension = needle.startswith('*.')
    for here,dirs,files in os.walk(path,followlinks=False):
        if stop.is_set():
            return 'Stopped'
        if exclude:
            dirs[:] = [name for name in dirs if not exclude(name)]
            files = [name for name in files if not exclude(name)]
        for index,name in enumerate(dirs+files):
            hit = (index >= len(dirs) and name.casefold().endswith(needle[1:])
                   if extension else needle in name.casefold())
            if hit:
                matches.append(str((Path(here)/name).relative_to(path)))
    return '\n'.join(matches) or 'No matching names in accessible folders.'


def info(path):
    data = path.stat()
    modified = datetime.fromtimestamp(data.st_mtime).astimezone().strftime('%d %b %Y · %H:%M %Z')
    return f'{path.name}\n'+('Folder' if path.is_dir() else size(data.st_size))+'\nModified '+modified

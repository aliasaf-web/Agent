"""Move, copy and recycle workspace items. The user sees the plan before it runs."""
from dataclasses import dataclass
from datetime import datetime
import errno
import os
from pathlib import Path
import shutil
import stat
import urllib.parse

import permissions
import runtime

# A copy that needs more than this belongs in the terminal, not in a review dialog.
MAX_ITEMS = 2000
MAX_BYTES = 512 * 1024 * 1024
OPS = ('move','copy','trash')
TRASH = 'Trash'


def trash_home():
    """The freedesktop wastebasket. XDG data home, or its documented default."""
    base = os.environ.get('XDG_DATA_HOME') or ''
    root = Path(base) if base and Path(base).is_absolute() else Path.home()/'.local'/'share'
    return root/TRASH


def within(root,value):
    """Resolve one workspace-relative path and refuse anything outside it."""
    relative = Path(value)
    if relative.is_absolute() or '..' in relative.parts:
        raise ValueError('Use a relative path inside the workspace.')
    root = Path(root).resolve()
    path = root/relative
    if path.is_symlink():
        raise ValueError('Choose a file or folder, not a link.')
    resolved = path.resolve()
    if not resolved.is_relative_to(root):
        raise ValueError('That location is outside the workspace.')
    return resolved


def size(count):
    value = float(count)
    for unit in ('B','KiB','MiB','GiB','TiB'):
        if value<1024 or unit=='TiB':
            return f'{value:g} {unit}'
        value /= 1024


def contents(path):
    """Every entry under a folder, refusing links, devices and oversized trees."""
    items = []
    total = 0
    for here,folders,names in os.walk(path,followlinks=False):
        here = Path(here)
        for name in sorted(folders)+sorted(names):
            item = here/name
            info = item.lstat()
            if stat.S_ISLNK(info.st_mode):
                raise ValueError('This folder contains a link. Use the terminal for that one.')
            if not (stat.S_ISDIR(info.st_mode) or stat.S_ISREG(info.st_mode)):
                raise ValueError('This folder contains a special file. Use the terminal for that one.')
            total += info.st_size
            items.append((item.relative_to(path),info.st_size))
            if len(items)>MAX_ITEMS or total>MAX_BYTES:
                raise ValueError('This folder is too large to copy here. Use the terminal for that one.')
    return tuple(items)


def described(path,items):
    """One line the user can recognise: what it is, how big, how old."""
    info = path.lstat()
    when = datetime.fromtimestamp(info.st_mtime).astimezone().strftime('%d %b %Y')
    if stat.S_ISDIR(info.st_mode):
        total = sum(one for _,one in items)
        return f'Folder · {len(items)} items · {size(total)} · changed {when}'
    return f'File · {size(info.st_size)} · changed {when}'


@dataclass(frozen=True)
class Plan:
    """A checked plan. Nothing changes until apply() is called."""
    action: str
    root: Path
    source: Path
    destination: Path | None
    items: tuple
    detail: str

    def preview(self):
        lines = [str(self.source),self.detail,'']
        if self.action=='trash':
            lines.append('Move to the wastebasket. The user can restore it from there.')
        else:
            verb = 'Move' if self.action=='move' else 'Copy'
            lines.append(verb+' to')
            lines.append(str(self.destination))
            if self.action=='copy':
                lines.append('')
                lines.append('The original stays where it is.')
        return '\n'.join(lines)

    def apply(self):
        if self.action=='trash':
            return self._recycle()
        info = self.source.lstat()
        if self.action=='copy':
            self._copy()
            if self.source.is_dir():
                if tuple(contents(self.destination))!=self.items:
                    raise OSError('The copy does not match the original. Check both folders.')
            elif self.destination.stat().st_size!=info.st_size:
                raise OSError('The copy does not match the original. Check both files.')
            runtime.sync_directory(self.destination.parent)
            return f'Copied {self.source.name} to {self._where()}'
        try:
            os.rename(self.source,self.destination)
        except OSError as exc:
            if exc.errno==errno.EXDEV:
                raise ValueError('Agent can move items within one drive only. '
                                 'Copy this one, then recycle the original.') from None
            raise
        runtime.sync_directory(self.source.parent)
        runtime.sync_directory(self.destination.parent)
        if os.path.lexists(self.source) or not os.path.lexists(self.destination):
            raise OSError('Could not verify the move. Check both folders.')
        return f'Moved {self.source.name} to {self._where()}'

    def _where(self):
        parent = self.destination.parent
        try:
            here = parent.relative_to(self.root)
        except ValueError:
            return str(parent)
        return 'the workspace root' if here==Path('.') else str(here)

    def _copy(self):
        if self.source.is_dir():
            shutil.copytree(self.source,self.destination,copy_function=shutil.copy2)
        else:
            shutil.copy2(self.source,self.destination)

    def _recycle(self):
        folder = trash_home()
        files,records = folder/'files',folder/'info'
        for path in (files,records):
            path.mkdir(parents=True,exist_ok=True,mode=0o700)
        name = self.source.name
        for attempt in range(1,1000):
            candidate = name if attempt==1 else f'{name}.{attempt}'
            if os.path.lexists(files/candidate) or os.path.lexists(records/(candidate+'.trashinfo')):
                continue
            break
        else:
            raise ValueError('The wastebasket already holds too many copies of that name.')
        record = records/(candidate+'.trashinfo')
        text = ('[Trash Info]\nPath='+urllib.parse.quote(str(self.source),safe='/')+
                '\nDeletionDate='+datetime.now().strftime('%Y-%m-%dT%H:%M:%S')+'\n')
        # The record is written first, so a failure can never leave an untracked item.
        with record.open('x',encoding='utf-8') as f:
            f.write(text)
        try:
            os.rename(self.source,files/candidate)
        except OSError as exc:
            record.unlink(missing_ok=True)
            if exc.errno==errno.EXDEV:
                raise ValueError('Agent can recycle items on the same drive as the wastebasket only. '
                                 'Nothing was moved.') from None
            raise
        runtime.sync_directory(self.source.parent)
        runtime.sync_directory(files)
        if os.path.lexists(self.source) or not os.path.lexists(files/candidate):
            raise OSError('Could not verify the move to the wastebasket.')
        return f'Moved {name} to the wastebasket'


def prepare(task,root):
    """Check one file operation completely, before anyone approves it."""
    action = task['action']
    if action not in ('move','copy','trash'):
        raise ValueError('Unsupported operation.')
    root = Path(root).resolve()
    source = within(root,task['path'])
    if source==root:
        raise ValueError('Choose a file or folder inside the workspace, not the workspace itself.')
    if not os.path.lexists(source):
        raise ValueError('That file or folder is not in the workspace.')
    if source.is_symlink():
        raise ValueError('Choose a file or folder, not a link.')
    reason = permissions.path_reason(source)
    if reason:
        raise ValueError(reason)
    info = source.lstat()
    if not (stat.S_ISDIR(info.st_mode) or stat.S_ISREG(info.st_mode)):
        raise ValueError('Only ordinary files and folders can be changed here.')
    if not os.access(source.parent,os.W_OK | os.X_OK):
        raise ValueError('This folder cannot be changed by your user.')
    if action=='trash':
        if source.is_relative_to(trash_home().resolve()):
            raise ValueError('This item is already in the wastebasket.')
        items = contents(source) if source.is_dir() else ((Path(source.name),info.st_size),)
        return Plan(action,root,source,None,items,described(source,items))
    destination = within(root,task['to'])
    if destination==source:
        raise ValueError('The current and new paths are the same.')
    if source.is_dir() and destination.is_relative_to(source):
        raise ValueError('A folder cannot be placed inside itself.')
    if os.path.lexists(destination):
        raise ValueError('Something already exists at that path. Choose a new name.')
    if not destination.parent.is_dir():
        raise ValueError('The folder for the new path does not exist.')
    reason = permissions.path_reason(destination)
    if reason:
        raise ValueError(reason)
    items = contents(source) if source.is_dir() else ((Path(source.name),info.st_size),)
    if action=='copy' and not source.is_dir() and info.st_size>MAX_BYTES:
        raise ValueError('This file is too large to copy here. Use the terminal for that one.')
    if not os.access(destination.parent,os.W_OK | os.X_OK):
        raise ValueError('That folder cannot be changed by your user.')
    return Plan(action,root,source,destination,items,described(source,items))

"""Move, copy and recycle workspace items. The user sees the plan before it runs."""
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
import errno
import ctypes
import tempfile
from itertools import count
import os
from pathlib import Path
import shutil
import stat
import urllib.parse

import permissions
import runtime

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
    """Every entry under a folder, refusing links, devices and special files."""
    items = []
    def fail(exc):
        raise exc
    for here,folders,names in os.walk(path,followlinks=False,onerror=fail):
        folders.sort()
        here = Path(here)
        for name in sorted(folders)+sorted(names):
            item = here/name
            info = item.lstat()
            if stat.S_ISLNK(info.st_mode):
                raise ValueError('This folder contains a link. Use the terminal for that one.')
            if not (stat.S_ISDIR(info.st_mode) or stat.S_ISREG(info.st_mode)):
                raise ValueError('This folder contains a special file. Use the terminal for that one.')
            items.append((item.relative_to(path),0 if stat.S_ISDIR(info.st_mode) else info.st_size))
    return tuple(items)


def described(path,items):
    """One line the user can recognise: what it is, how big, how old."""
    info = path.lstat()
    when = datetime.fromtimestamp(info.st_mtime).astimezone().strftime('%d %b %Y')
    if stat.S_ISDIR(info.st_mode):
        total = sum(one for _,one in items)
        return f'Folder · {len(items)} items · {size(total)} · changed {when}'
    return f'File · {size(info.st_size)} · changed {when}'


def identity(path):
    if path.resolve()!=path:
        raise ValueError('The selected location changed. Review the operation again.')
    st = path.lstat()
    return st.st_dev,st.st_ino


def snapshot(source,items):
    def stamp(path):
        st = path.lstat()
        return st.st_dev,st.st_ino,st.st_mode,st.st_size,st.st_ctime_ns
    return (stamp(source),*(stamp(source/key) for key,_ in items if source.is_dir()))


def publish(source,destination,parents):
    """Linux renameat2 with RENAME_NOREPLACE. Never fall back to replacing a file."""
    rename = getattr(ctypes.CDLL(None,use_errno=True),'renameat2',None)
    if rename is None:
        raise OSError(errno.ENOTSUP,'This system cannot guarantee a non-replacing move.')
    with opened_directory(source.parent,parents[0]) as src, opened_directory(destination.parent,parents[1]) as dst:
        if rename(src,os.fsencode(source.name),dst,os.fsencode(destination.name),1):
            code = ctypes.get_errno()
            raise OSError(code,os.strerror(code))



@contextmanager
def opened_directory(path,expected):
    fd = os.open(path,os.O_DIRECTORY|os.O_NOFOLLOW|os.O_RDONLY)
    try:
        st = os.fstat(fd)
        if (st.st_dev,st.st_ino)!=expected or path.resolve()!=path:
            raise ValueError('The parent folder changed during review.')
        yield fd
    finally:
        os.close(fd)


def checked_copy(source,destination):
    with open(source,'rb',opener=lambda p,f:os.open(p,f|os.O_NOFOLLOW)) as original, open(destination,'xb+') as copy:
        shutil.copyfileobj(original,copy)
        copy.flush()
        os.fsync(copy.fileno())
        original.seek(0)
        copy.seek(0)
        while True:
            block = original.read(1024*1024)
            if block!=copy.read(1024*1024):
                raise OSError('The copied data did not verify.')
            if not block:
                break
    shutil.copystat(source,destination,follow_symlinks=False)
    return destination


@dataclass(frozen=True)
class Plan:
    """A checked plan. Nothing changes until apply() is called."""
    action: str
    root: Path
    source: Path
    destination: Path | None
    items: tuple
    detail: str
    stamps: tuple
    parents: tuple

    def validate(self):
        if (identity(self.source.parent)!=self.parents[0] or
                self.destination and identity(self.destination.parent)!=self.parents[1] or
                snapshot(self.source,self.items)!=self.stamps):
            raise ValueError('The item changed during approval. Review the operation again.')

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
        self.validate()
        if self.action=='trash':
            return self._recycle()
        if self.action=='copy':
            # Stage privately on the destination filesystem. A partial copy
            # never becomes visible at the requested name.
            with tempfile.TemporaryDirectory(dir=self.destination.parent) as stage:
                target = Path(stage)/'copy'
                if self.source.is_dir():
                    shutil.copytree(self.source,target,symlinks=True,copy_function=checked_copy)
                    if contents(target)!=self.items:
                        raise OSError('Folder contents changed while copying.')
                else:
                    checked_copy(self.source,target)
                self.validate()
                publish(target,self.destination,(identity(target.parent),self.parents[1]))
            runtime.sync_directory(self.destination.parent)
            return f'Copied {self.source.name} to {self._where()}'
        try:
            publish(self.source,self.destination,self.parents)
        except OSError as exc:
            if getattr(exc,'errno',None)==errno.EXDEV:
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

    def _recycle(self):
        folder = trash_home()
        files,records = folder/'files',folder/'info'
        for path in (files,records):
            path.mkdir(parents=True,exist_ok=True,mode=0o700)
        name = self.source.name
        for attempt in count(1):
            candidate = name if attempt==1 else f'{name}.{attempt}'
            if os.path.lexists(files/candidate) or os.path.lexists(records/(candidate+'.trashinfo')):
                continue
            break
        record = records/(candidate+'.trashinfo')
        text = ('[Trash Info]\nPath='+urllib.parse.quote(str(self.source),safe='/')+
                '\nDeletionDate='+datetime.now().strftime('%Y-%m-%dT%H:%M:%S')+'\n')
        # The record is written first, so a failure can never leave an untracked item.
        with record.open('x',encoding='utf-8') as f:
            f.write(text)
        try:
            self.validate()
            publish(self.source,files/candidate,(self.parents[0],identity(files)))
        except (OSError,ValueError) as exc:
            record.unlink(missing_ok=True)
            if getattr(exc,'errno',None)==errno.EXDEV:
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
        return Plan(action,root,source,None,items,described(source,items),
                    snapshot(source,items),(identity(source.parent),))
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
    if not os.access(destination.parent,os.W_OK | os.X_OK):
        raise ValueError('That folder cannot be changed by your user.')
    return Plan(action,root,source,destination,items,described(source,items),
                snapshot(source,items),(identity(source.parent),identity(destination.parent)))

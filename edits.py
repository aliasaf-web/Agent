"""Preview a precise change and verify that the approved file has not changed."""
from dataclasses import dataclass
import difflib
import os
from pathlib import Path
import stat
import tempfile
import runtime

MAX_BYTES = 1_000_000


@dataclass(frozen=True)
class Edit:
    path: Path
    before: bytes
    after: bytes
    info: os.stat_result
    diff: str

    def apply(self):
        temp = None
        try:
            with tempfile.NamedTemporaryFile(dir=self.path.parent,delete=False) as f:
                temp = Path(f.name)
                f.write(self.after)
                f.flush()
                os.fchmod(f.fileno(),stat.S_IMODE(self.info.st_mode))
                os.fsync(f.fileno())
            actual = self.path.lstat()
            if (self.path.resolve()!=self.path or not os.path.samestat(actual,self.info) or
                    actual.st_ctime_ns!=self.info.st_ctime_ns or self.path.read_bytes()!=self.before):
                raise ValueError('The file changed after preview. Review a fresh copy.')
            os.replace(temp,self.path)
            temp = None
            runtime.sync_directory(self.path.parent)
            if self.path.read_bytes()!=self.after:
                raise OSError('Could not verify the edited file.')
            return 'Updated and verified '+self.path.name
        finally:
            if temp:
                temp.unlink(missing_ok=True)


def prepare(root,task):
    path = root/task['path']
    if path.is_symlink() or not path.resolve().is_relative_to(root):
        raise ValueError('Choose a regular workspace file.')
    path = path.resolve()
    if not os.access(path.parent,os.W_OK | os.X_OK):
        raise ValueError('Choose a file in a folder you can write to.')
    info = path.stat()
    if (not stat.S_ISREG(info.st_mode) or info.st_nlink!=1 or info.st_size>MAX_BYTES
            or info.st_uid!=os.getuid() or info.st_mode & (stat.S_ISUID | stat.S_ISGID)
            or not os.access(path,os.W_OK)):
        raise ValueError('Choose a writable text file you own, up to 1 MB, without hard links.')
    before = path.read_bytes()
    text = before.decode('utf-8')
    old,new = task['old'],task['new']
    if '\0' in text or not old or text.count(old)!=1 or old==new:
        raise ValueError('The original passage must match exactly once and the new text must differ.')
    replaced = text.replace(old,new,1)
    after = replaced.encode('utf-8')
    if len(after)>MAX_BYTES:
        raise ValueError('The edited file would exceed 1 MB.')
    diff = '\n'.join(difflib.unified_diff(text.splitlines(),replaced.splitlines(),
                     fromfile='Original',tofile='Proposed',lineterm=''))
    if not diff or len(diff)>32000:
        raise ValueError('Choose a smaller, visible change to review.')
    return Edit(path,before,after,info,diff)

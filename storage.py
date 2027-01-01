"""Private local conversations and legacy provider profiles."""
from datetime import datetime
import json
import os
from pathlib import Path
import re
import tempfile
import time
from urllib.parse import urlsplit
from uuid import uuid4

DATA = Path(os.getenv('XDG_DATA_HOME') or Path.home()/'.local/share')/'aliasaf-agent'


def profile(url, model):
    u = urlsplit(url)
    if (not u.hostname or u.username is not None or u.query or u.fragment
            or not model or u.scheme not in ('http','https')):
        raise ValueError('Enter a model ID and base URL without credentials, query or fragment.')
    return dict(url=url,model=model)


def _write(dest,data):
    dest.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
    temp = None
    try:
        with tempfile.NamedTemporaryFile('w',dir=dest.parent,delete=False,encoding='utf8') as f:
            temp = Path(f.name)
            json.dump(data,f,ensure_ascii=False)
        os.replace(temp,dest)
        temp = None
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)


def save(kind,data):
    dest = DATA/kind/(datetime.now().strftime('%Y%m%d-%H%M%S-%f')+'.json')
    _write(dest,data)
    return dest


def auto_title(log):
    """Use a short, substantive user request. Never send chat text for titling."""
    first = ''
    for role,body in log:
        if role!='You':
            continue
        text = ' '.join(body.replace('\0','�').split())
        if not text:
            continue
        first = first or text
        if re.fullmatch(r'(?:hi|hey|hello|good (?:morning|afternoon|evening))(?: there)?[!.?]*',text,re.I):
            continue
        text = re.sub(r'^(?:(?:hi|hey|hello)[,!]?\s+)?(?:please\s+)?(?:(?:can|could|would) you\s+)?'
                      r'(?:please\s+)?(?:help me (?:to )?|tell me\s+)?', '', text, flags=re.I) or text
        first = text
        break
    text = (first or 'New chat').strip()
    if len(text)>64:
        head = text[:63].rstrip()
        text = (head.rsplit(' ',1)[0] if ' ' in head[32:] else head)+'…'
    return text[:1].upper()+text[1:]


def title(data):
    custom = data.get('title')
    if isinstance(custom,str) and custom.strip():
        return ' '.join(custom.replace('\0','�').split())[:100]
    return auto_title(data['log'])


def _valid_chat(data):
    log = data.get('log')
    history = data.get('history',[])
    return (isinstance(log,list) and log and
            all(isinstance(row,list) and len(row)==2 and all(isinstance(v,str) for v in row)
                for row in log) and isinstance(history,list) and
            all(isinstance(m,dict) and m.get('role') in ('user','assistant') and
                isinstance(m.get('content'),str) for m in history) and
            isinstance(data.get('provider',''),str))


def items(kind):
    for path in sorted((DATA/kind).glob('*.json'),reverse=True):
        try:
            if path.is_symlink() or not path.is_file():
                continue
            data = json.loads(path.read_text(encoding='utf8'))
            if not isinstance(data,dict):
                continue
            if kind=='profiles':
                data = profile(data['url'],data['model'])
                caption = data['model']+' · '+data['url']
            elif _valid_chat(data):
                caption = title(data)
            else:
                continue
            yield path,caption,data
        except (ValueError,KeyError,IndexError,TypeError,OSError,RecursionError):
            continue


class Chats:
    """Cache sidebar entries and retry failed writes without losing the open conversation."""
    def __init__(self):
        self.records = {}
        self.pending = set()
        for path,_,data in items('chats'):
            if not isinstance(data.get('updated_ns'),int):
                try:
                    data['updated_ns'] = path.stat().st_mtime_ns
                except OSError:
                    continue
            self.records[path] = data

    def recent(self):
        return sorted(self.records,key=lambda p:self.records[p]['updated_ns'],reverse=True)

    def update(self,path,log,history,provider,workspace=None):
        if not log:
            return None
        if path is None:
            path = DATA/'chats'/(uuid4().hex+'.json')
            self.records[path] = {}
        data = self.records[path]
        if workspace is not None:
            data['workspace'] = str(workspace)
        data.update(log=list(log),history=list(history),provider=provider,updated_ns=time.time_ns())
        self.pending.add(path)
        return path

    def rename(self,path,name):
        name = ' '.join(name.split())
        if not name or len(name)>100:
            raise ValueError('Enter a chat name of up to 100 characters.')
        self.records[path]['title'] = name
        self.pending.add(path)

    def delete(self,path):
        if path not in self.records:
            raise KeyError(path)
        path.unlink(missing_ok=True)
        self.pending.discard(path)
        del self.records[path]

    def flush(self):
        for path in tuple(self.pending):
            try:
                _write(path,self.records[path])
            except (OSError,ValueError,TypeError):
                continue
            self.pending.remove(path)
        return not self.pending

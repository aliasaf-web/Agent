"""Private local conversations and legacy provider profiles."""
from datetime import datetime
import json
import os
from pathlib import Path
import re
import shutil
import runtime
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
    runtime.write_json(dest,data)


def save(kind,data):
    dest = DATA/kind/(datetime.now().strftime('%Y%m%d-%H%M%S-%f')+'.json')
    _write(dest,data)
    return dest


def displayed(text,cards=()):
    """Recover the caption and display-only cards. Legacy chats saved names alone."""
    if cards:
        suffix = 'Attached · '+', '.join(c['name'] for c in cards)
        return text.removesuffix(suffix).rstrip(),cards
    caption,mark,names = text.rpartition('\n\nAttached · ')
    if mark and names and '\n' not in names:
        if caption=='Describe the attached items.':
            caption = ''
        return caption,[dict(kind='file',name=names,detail='Earlier attachment')]
    return text,[]


def auto_title(log,attachments=None):
    """Use a short, substantive user request. Never send chat text for titling."""
    first = ''
    for index,(role,body) in enumerate(log):
        if role!='You':
            continue
        body,cards = displayed(body,(attachments or {}).get(str(index),()))
        if not body and cards:
            if len(cards)>1:
                body = f'{len(cards)} attachments'
            elif cards[0]['kind']=='image':
                body = 'Screenshot' if cards[0]['name'].lower().startswith(('clipboard','screenshot')) else 'Photo'
            else:
                body = cards[0]['name']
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
    return auto_title(data['log'],data.get('attachments'))


def _checked_cards(data):
    """Ignore malformed optional metadata without discarding a readable conversation."""
    raw = data.get('attachments')
    if not isinstance(raw,dict):
        return {}
    clean = {}
    for index,(role,_) in enumerate(data['log']):
        cards = raw.get(str(index))
        if role!='You' or not isinstance(cards,list) or not 0<len(cards)<=12:
            continue
        if all(isinstance(c,dict) and c.get('kind') in ('image','file','folder') and
               all(isinstance(c.get(k),str) and c[k].isprintable() for k in ('detail','name'))
               for c in cards):
            clean[str(index)] = cards
    return clean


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
                if 'attachments' in data:
                    data['attachments'] = _checked_cards(data)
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
        self.images = {}
        for path,_,data in items('chats'):
            if not isinstance(data.get('updated_ns'),int):
                try:
                    data['updated_ns'] = path.stat().st_mtime_ns
                except OSError:
                    continue
            self.records[path] = data
        self.collect_previews()

    def collect_previews(self):
        """Only retire old generated preview pairs whose chat is definitely gone."""
        parent = DATA/'previews'
        if parent.is_symlink() or (DATA/'chats').is_symlink():
            return
        cutoff = time.time()-7*86400
        try:
            folders = list(parent.iterdir())
        except OSError:
            return
        for folder in folders:
            try:
                if (folder.is_symlink() or not folder.is_dir() or
                        not re.fullmatch(r'[0-9a-f]{32}\.json',folder.name) or
                        folder.stat().st_mtime>=cutoff):
                    continue
                chat = DATA/'chats'/folder.name
                try:
                    chat.lstat()
                except FileNotFoundError:
                    pass
                else:
                    continue  # Preserve data for unparseable or inaccessible chats too.
                for f in folder.iterdir():
                    if (re.fullmatch(r'[0-9a-f]{32}\.(view|thumb)',f.name) and
                            not f.is_symlink() and f.is_file() and f.stat().st_mtime<cutoff):
                        f.unlink()
                if not any(folder.iterdir()):
                    folder.rmdir()
            except OSError:
                runtime.event('preview','failed')

    def recent(self):
        return sorted(self.records,key=lambda p:self.records[p]['updated_ns'],reverse=True)

    def update(self,path,log,history,provider,workspace=None,items=()):
        if not log:
            return None
        if path is None:
            path = DATA/'chats'/(uuid4().hex+'.json')
            self.records[path] = {}
        data = self.records[path]
        if items:
            cards = []
            for item in items:
                card = dict(name=item.name,kind=item.kind,detail=item.detail)
                if item.kind=='image':
                    key = uuid4().hex
                    card['preview'] = key
                    self.images.setdefault(path,{})[key] = (item.preview,item.image)
                cards.append(card)
            data.setdefault('attachments',{})[str(len(log)-1)] = cards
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
        directory = self._directory(path)
        path.unlink(missing_ok=True)
        try:
            if directory.exists():
                shutil.rmtree(directory)
            runtime.sync_directory(path.parent)
        except OSError:
            runtime.event('preview','failed')
            cleaned = False
        else:
            cleaned = True
        self.images.pop(path,None)
        self.pending.discard(path)
        del self.records[path]
        return cleaned

    def _directory(self,path):
        parent = DATA/'previews'
        folder = parent/path.name
        if parent.is_symlink() or folder.is_symlink():
            raise OSError('Invalid preview directory.')
        return folder

    def preview(self,path,key,large=False):
        if path not in self.records or not isinstance(key,str) or not re.fullmatch('[0-9a-f]{32}',key):
            return None
        pair = self.images.get(path,{}).get(key)
        if pair:
            return pair[int(large)]
        try:
            file = self._directory(path)/(key+('.view' if large else '.thumb'))
            if file.is_file() and not file.is_symlink() and file.stat().st_size<=12*1024*1024:
                return file.read_bytes()
        except OSError:
            pass
        return None

    def _save_images(self,path):
        if path not in self.images:
            return
        directory = self._directory(path)
        directory.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
        directory.mkdir(mode=0o700,exist_ok=True)
        for key,pair in self.images[path].items():
            for suffix,content in zip(('.thumb','.view'),pair):
                runtime.replace(directory/(key+suffix),content)

    def flush(self):
        for path in tuple(self.pending):
            try:
                self._save_images(path)
                _write(path,self.records[path])
            except (OSError,ValueError,TypeError):
                runtime.event('chat','failed')
                continue
            self.images.pop(path,None)
            self.pending.remove(path)
        return not self.pending

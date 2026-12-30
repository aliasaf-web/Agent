"""Direct requests run without model access or shell commands."""
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from itertools import islice
from pathlib import Path
import re
import os
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, build_opener
from xml.etree import ElementTree as ET

PLACES = ('Downloads', 'Documents', 'Desktop', 'Pictures', 'Music', 'Videos')
WEB = ('news', 'search')


def direct(prompt, mode='Auto'):
    text = ' '.join(prompt.split()).rstrip('?!.').replace('’',"'")
    if mode == 'Web' and not prompt.startswith('/'):
        return dict(action='search', query=prompt)
    if mode == 'News' and not prompt.startswith('/'):
        return dict(action='news', query='' if text.lower() in ('latest','headlines') else prompt)
    name, _, arg = prompt.partition(' ')
    arg = arg.strip()
    if name.startswith('/') and name not in ('/list','/info','/read','/mkdir','/news','/web','/find'):
        raise ValueError('Unknown shortcut. Open Tools and approvals for commands.')
    if name in ('/news', '/web', '/find'):
        if not arg and name != '/news':
            raise ValueError('Add your search terms after '+name)
        if name == '/find':
            return dict(action='find', path='.', query=arg)
        return dict(action='news' if name == '/news' else 'search', query=arg)
    if name in ('/list','/info','/read','/mkdir'):
        if not arg and name in ('/read','/mkdir'):
            raise ValueError('Add a path after '+name)
        return dict(action=name[1:], path=arg or '.')
    prefix = r"(?:please )?(?:(?:can you |could you )?(?:show me |give me |get me |tell me |fetch |get ))?"
    news = re.fullmatch(prefix+r"(?:what(?:'s| is| are) )?(?:the )?(?:(?:latest|today['’]s|current|breaking|top|live|recent) )?(?:news|headlines|news headlines)(?: today)?(?: (?:on|about|for|in) (.+))?", text, re.I)
    if news:
        return dict(action='news', query=news[1] or '')
    web = re.fullmatch(r'(?:please )?(?:search the web|search online|web search|search the internet)(?: for)? (.+)',text,re.I)
    if web:
        return dict(action='search', query=web[1])
    folder = re.fullmatch(prefix+r"(?:(?:what(?:'s| is) (?:inside|in)|list(?: all)?(?: files)?(?: (?:inside|in))?|files in) )?(?:(?:my|the) )?("+ '|'.join(PLACES) +r"|this folder|workspace)(?: folder| directory)?",text,re.I)
    if folder:
        return dict(action='list',path=folder[1].title() if folder[1].title() in PLACES else '.')
    return None


def target(task, root, places):
    """Switch roots only for an explicitly named personal folder in a direct request."""
    name = task.get('path','').removeprefix('~/').rstrip('/').title()
    if task['action'] in ('list','info') and name in PLACES and name in places:
        return dict(action=task['action'],path='.'), places[name]
    return task, root


def local_folder(task,root):
    path = (root/task['path']).resolve()
    if not path.is_relative_to(root):
        raise ValueError('Choose the folder as your workspace first.')
    return path


def auto_allowed(task,direct,policy):
    if not direct:
        return False
    return ((task['action']=='list' and policy['local']) or
            (task['action'] in WEB and policy['web']))


def feed(url):
    req = Request(url,headers={'User-Agent':'AliasafAgent/0.2'})
    with build_opener().open(req,timeout=12) as response:
        raw = response.read(2_000_000)
    if b'<!ENTITY' in raw.upper():
        raise ValueError('Unsupported feed')
    items = []
    for item in ET.fromstring(raw).iter('item'):
        title = ' '.join(item.findtext('title','').split())
        link = item.findtext('link','').strip()
        if not title or urlsplit(link).scheme not in ('https','http'):
            continue
        date = item.findtext('pubDate','')
        try:
            date = parsedate_to_datetime(date).astimezone(timezone.utc).strftime('%d %b %Y · %H:%M UTC')
        except (ValueError,TypeError,OverflowError):
            date = ''
        summary = ' '.join(item.findtext('description','').split())
        if '<' in summary or summary == title:
            summary = ''
        items.append('\n'.join(filter(None,(title,date,summary[:320],link))))
        if len(items) == 8:
            break
    if not items:
        raise ValueError('No results returned')
    return '\n\n'.join(items)


def news(query):
    url = 'https://news.google.com/rss'
    if query:
        url += '/search'
    else:
        try:
            return feed('https://feeds.bbci.co.uk/news/rss.xml')
        except (OSError, ValueError, ET.ParseError):
            pass
    return feed(url+'?'+urlencode(dict(hl='en-GB',gl='GB',ceid='GB:en',**({'q':query} if query else {}))))


def listing(path):
    entries = list(islice(path.iterdir(),301))
    lines = []
    for p in sorted(entries[:300],key=lambda p:p.name.casefold()):
        try:
            kind = 'Link' if p.is_symlink() else ('Folder' if p.is_dir() else size(p.stat().st_size))
        except OSError:
            kind = 'Unavailable'
        lines.append(f'{p.name}   ·   {kind}')
    if len(entries)>300:
        lines.append('More entries omitted.')
    return '\n'.join(lines) or '(empty folder)'


def size(n):
    for unit in ('B','KiB','MiB','GiB','TiB'):
        if n<1024 or unit=='TiB':
            return f'{n:g} {unit}'
        n /= 1024


def find(path,query,stop):
    if not path.is_dir() or not query.strip():
        raise ValueError('Choose a folder and a non-empty filename fragment.')
    matches = []
    count = 0
    for here,dirs,files in os.walk(path,followlinks=False):
        if stop.is_set():
            return 'Stopped'
        for name in dirs+files:
            count += 1
            if query.casefold() in name.casefold():
                matches.append(str((Path(here)/name).relative_to(path)))
            if count>=20000 or len(matches)>=100:
                return '\n'.join(matches+['Search limit reached.'])
    return '\n'.join(matches) or 'No matching names in accessible folders.'


def info(path):
    data = path.stat()
    modified = datetime.fromtimestamp(data.st_mtime).astimezone().strftime('%d %b %Y · %H:%M %Z')
    return f'{path.name}\n'+('Folder' if path.is_dir() else size(data.st_size))+'\nModified '+modified

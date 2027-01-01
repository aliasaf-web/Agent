"""Direct requests run without model access or shell commands."""
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from itertools import islice
from pathlib import Path
import re
import os
import packages
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, build_opener
from xml.etree import ElementTree as ET

PLACES = ('Downloads', 'Documents', 'Desktop', 'Pictures', 'Music', 'Videos')
WEB = ('news', 'search')


def refers_to_result(prompt):
    text = ' '.join(prompt.casefold().split()).strip('?! .')
    return bool(packages.version_question(prompt) or re.search(
        r"\b(?:this|that|it|these|them|those|the (?:first|second|third|last|results|headlines|list|output))\b",
        text) or re.match(r'^(?:what|why|how many|which one|summari[sz]e|explain)$',text))


def direct(prompt, previous_package=None, *, connected=False, quick_web=False):
    """Reserve local operations and explicit shortcuts. Let a connected model handle open questions."""
    package = packages.parse_request(prompt, previous_package)
    if package:
        return package
    if packages.version_question(prompt):
        # A bare "what's the latest version?" is not a public search query.
        return None
    text = ' '.join(prompt.split()).rstrip('?!.').replace('’',"'")
    name, _, arg = prompt.partition(' ')
    arg = arg.strip()
    if name.startswith('/') and name not in ('/list','/info','/read','/mkdir','/news','/web','/find'):
        raise ValueError('Unknown shortcut. Describe your request in words.')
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
    # Only send clear, single-purpose requests straight to a tool.
    # Leave conversation and multi-step tasks to the configured model.
    prefix = r"(?:please )?(?:(?:can|could|would) you )?"
    request = re.sub('^'+prefix, '', text, flags=re.I)
    request = re.sub(r' please$', '', request, flags=re.I)
    if re.search(r'\b(?:then|after that|and (?:create|save|write|summari[sz]e|read|list|find))\b',
                 request,re.I):
        return None
    folder_name = re.fullmatch(
        r'(?:create|make) (?:a |the )?(?:new )?(?:folder|directory) (?:named |called )?'
        r'([\w.-]+)',request,re.I)
    if folder_name and folder_name[1] not in ('.','..'):
        return dict(action='mkdir',path=folder_name[1])
    ask = r"(?:(?:show|give|get|tell|find) me |fetch |get |show )?"
    folder = re.fullmatch(
        ask+r"(?:(?:what(?:'s| is) (?:inside|in)|list(?: all)?(?: files)?(?: (?:inside|in))?|files in) )?"
        r"(?:(?:my|the) )?("+'|'.join(PLACES)+r"|this folder|workspace)(?: folder| directory)?",
        request, re.I)
    if folder:
        place = folder[1].title()
        # In conversation a topic name alone is not a request to inspect personal files.
        if connected and request.casefold()==folder[1].casefold():
            return None
        return dict(action='list', path=place if place in PLACES else '.')
    files = re.fullmatch(
        r"(?:find|list|show|search for)(?: me)?(?: all)?(?: my| the)? "
        r"(pdf|txt|png|jpg|jpeg|docx|xlsx|csv|mp3|mp4|zip|deb)(?: files|s)"
        r"(?: in (?:this folder|the workspace))?", request, re.I)
    if files:
        return dict(action='find', path='.', query='*.'+files[1].lower())

    if connected and not quick_web:
        return None
    news = re.fullmatch(
        ask+r"(?:what(?:'s| is| are) )?(?:the )?(?:(?:latest|today's|current|breaking|top|live|recent) )?"
        r"(?:news|headlines|news headlines)(?: today)?(?: (?:on|about|for|in|from) (.+))?",
        request, re.I)
    if news:
        return dict(action='news',query=news[1] or '')

    web = re.fullmatch(
        r"(?:search (?:the web|online|the internet)|web search|look up online)"
        r"(?: for)? (.+)|(?:look up|find|search for) (.+) online",request,re.I)
    if web:
        return dict(action='search',query=web[1] or web[2])

    if connected:
        return None
    # Offline fallback only. Never intercept open questions when a model is selected.
    # Avoid treating personal data or local tasks as public search terms.
    if re.search(r"\b(?:my|mine|our|local|workspace|folder|file|files|password|secret|token)\b|[/\\@]",request,re.I):
        return None
    topic = re.fullmatch(
        ask+r"(?:what(?:'s| is| are) )?(?:the )?(?:latest|today's|breaking|top|recent) "
        r"([\w &'-]{1,60}?) (?:news|headlines)(?: today)?",request,re.I)
    if not topic:
        topic = re.fullmatch(
            ask+r"(?:the )?(uk|world|business|sport|sports|football|tech|technology|science|local politics|politics)"
            r" (?:news|headlines)(?: today)?",request,re.I)
    if topic:
        return dict(action='news',query=topic[1])

    current = (
        r"who won .*\b(?:today|yesterday|last night|match|game|race|election|final)\b.*",
        r"(?:what(?:'s| is| was) )?(?:the )?(?:weather|forecast|live score|current price|exchange rate) "
        r"(?:in|for|of|between|today|tomorrow|now)\b.*",
        r"(?:what(?:'s| is) |who is )(?:the )?(?:current|latest) .+",
        r"(?:what(?:'s| is| was) )?(?:the )?score (?:of|in|for) .+",
    )
    if any(re.fullmatch(ask+pattern,request,re.I) for pattern in current):
        return dict(action='search',query=request)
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
    needle = query.casefold()
    extension = needle.startswith('*.')
    for here,dirs,files in os.walk(path,followlinks=False):
        if stop.is_set():
            return 'Stopped'
        for index,name in enumerate(dirs+files):
            count += 1
            hit = (index >= len(dirs) and name.casefold().endswith(needle[1:])
                   if extension else needle in name.casefold())
            if hit:
                matches.append(str((Path(here)/name).relative_to(path)))
            if count>=20000 or len(matches)>=100:
                return '\n'.join(matches+['Search limit reached.'])
    return '\n'.join(matches) or 'No matching names in accessible folders.'


def info(path):
    data = path.stat()
    modified = datetime.fromtimestamp(data.st_mtime).astimezone().strftime('%d %b %Y · %H:%M %Z')
    return f'{path.name}\n'+('Folder' if path.is_dir() else size(data.st_size))+'\nModified '+modified

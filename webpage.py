"""Read an approved public HTTPS document without scripts, cookies or redirects."""
import runtime
import re
from html.parser import HTMLParser
from http.client import HTTPSConnection
import ipaddress
import socket
import ssl
import time
from urllib.parse import urlsplit, urlunsplit, urljoin

MAX_PAGE = 1_500_000
CHUNK = 65536
DEADLINE = 20
STOPPED = 'Reading stopped.'
TOO_SLOW = 'The page took too long to arrive.'


class Text(HTMLParser):
    skip = {'script','style','noscript','svg','nav','footer','template','iframe'}
    boundaries = {'p','li','h1','h2','h3','h4','h5','h6','div','br','tr','section','article','title','pre','main'}

    def __init__(self,base):
        super().__init__()
        self.base = base
        self.parts = []
        self.primary = []
        self.main = []
        self.depth = {'article':0,'main':0}
        self.href = None
        self.pre = False
        self.hidden = 0

    def add(self,value):
        self.parts.append(value)
        if self.depth['article']:
            self.primary.append(value)
        if self.depth['main']:
            self.main.append(value)

    def handle_starttag(self,tag,attrs):
        if tag in self.skip:
            self.hidden += 1
        if self.hidden:
            return
        if tag in self.depth:
            self.depth[tag] += 1
        if tag in self.boundaries:
            self.add('\n')
        if tag=='pre':
            self.pre = True
        if tag=='a':
            self.href = None
            href = (dict(attrs).get('href') or '').strip()
            if href and not href.startswith('#') and len(href)<=4096:
                try:
                    url = urljoin(self.base,href)
                    address(url)
                    self.href = url
                except (ValueError,UnicodeError):
                    pass

    def handle_endtag(self,tag):
        if tag in self.skip:
            self.hidden = max(0,self.hidden-1)
        if self.hidden:
            return
        if tag=='a' and self.href:
            self.add(' ('+self.href+')')
            self.href = None
        if tag=='pre':
            self.pre = False
        if tag in self.boundaries:
            self.add('\n')
        if tag in self.depth:
            self.depth[tag] = max(0,self.depth[tag]-1)

    def handle_data(self,data):
        if not self.hidden:
            self.add(data if self.pre else re.sub(r'\s+',' ',data))

    def text(self):
        # Put article text ahead of long site navigation and directory tables.
        for parts in (self.primary,self.main,self.parts):
            text = '\n'.join(line.rstrip() for line in ''.join(parts).splitlines() if line.strip())
            if text.strip():
                return text.strip()
        return ''


def address(url):
    parsed = urlsplit(url)
    if (parsed.scheme!='https' or not parsed.hostname or parsed.port not in (None,443)
            or parsed.username is not None or any(c.isspace() or ord(c)<32 for c in url)
            or '\\' in url or '%' in parsed.hostname or len(url)>4096):
        raise ValueError('Use a public HTTPS article URL on the standard port without credentials.')
    host = parsed.hostname.encode('idna').decode('ascii')
    target = urlunsplit(('','',parsed.path or '/',parsed.query,''))
    return host,target


class PublicConnection(HTTPSConnection):
    def connect(self):
        addresses = socket.getaddrinfo(self.host,443,type=socket.SOCK_STREAM)
        for *_,sockaddr in addresses:
            ip = ipaddress.ip_address(sockaddr[0])
            if not ip.is_global or ip.is_multicast or ip.is_reserved:
                raise ValueError('Only public web pages are supported.')
        # Connect to a checked numeric address while authenticating the original hostname.
        for *_,sockaddr in addresses:
            try:
                raw = socket.create_connection((sockaddr[0],443),timeout=self.timeout)
            except OSError:
                continue
            try:
                self.sock = ssl.create_default_context().wrap_socket(raw,server_hostname=self.host)
                return
            except Exception:
                raw.close()
                raise
        raise OSError('Could not reach this page.')


def remaining(end):
    """One wall-clock budget for the whole read, not one timeout per socket call."""
    left = end-time.monotonic()
    if left<=0:
        raise ValueError(TOO_SLOW)
    return left


def arm(response,seconds):
    """Keep the socket timeout inside the remaining budget when we can reach it."""
    sock = getattr(response,'fp',None)
    sock = getattr(sock,'raw',None) if sock is not None else None
    for candidate in (getattr(sock,'_sock',None),getattr(sock,'sock',None)):
        try:
            candidate.settimeout(seconds)
            return
        except (AttributeError,OSError):
            continue


def body(response,stop,end):
    """Read at most MAX_PAGE bytes. A trickling server cannot hold the request open."""
    raw = bytearray()
    stream = getattr(response,'read1',None)
    while True:
        if stop is not None and stop.is_set():
            raise ValueError(STOPPED)
        arm(response,min(12.0,remaining(end)))
        try:
            block = stream(CHUNK) if stream else None
        except (TimeoutError,socket.timeout):
            raise ValueError(TOO_SLOW) from None
        if not isinstance(block,(bytes,bytearray)):
            # No incremental reader (or a stub): keep the single-shot contract.
            stream = None
            try:
                raw.extend(response.read(MAX_PAGE+1))
            except (TimeoutError,socket.timeout):
                raise ValueError(TOO_SLOW) from None
            if stop is not None and stop.is_set():
                raise ValueError(STOPPED)
            if len(raw)>MAX_PAGE:
                raise ValueError('This page is too large to read.')
            return bytes(raw)
        if stop is not None and stop.is_set():
            raise ValueError(STOPPED)
        if not block:
            return bytes(raw)
        raw.extend(block)
        if len(raw)>MAX_PAGE:
            raise ValueError('This page is too large to read.')


def read(url,stop=None,deadline=DEADLINE):
    host,target = address(url)
    end = time.monotonic()+deadline
    conn = PublicConnection(host,timeout=min(12,deadline))
    try:
        conn.request('GET',target,headers={'Accept':'text/html, text/plain','User-Agent':runtime.USER_AGENT})
        response = conn.getresponse()
        if response.status!=200:
            reason = f'The server returned HTTP {response.status}.'
            if 300<=response.status<400:
                reason += ' Redirects are disabled. Share the final URL.'
            raise ValueError(reason)
        kind = response.headers.get_content_type()
        if kind not in ('text/plain','text/html','application/xhtml+xml'):
            raise ValueError('Only text and HTML pages are supported.')
        raw = body(response,stop,end)
        body_text = raw.decode(response.headers.get_content_charset() or 'utf-8',errors='replace')
    finally:
        conn.close()
    if kind!='text/plain':
        parser = Text(url)
        parser.feed(body_text)
        parser.close()
        body_text = parser.text()
    if not body_text.strip():
        raise ValueError('No readable text was returned.')
    return url+'\n'+body_text.strip()

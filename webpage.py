"""Read an approved public HTTPS document without scripts, cookies or redirects."""
import runtime
from html.parser import HTMLParser
from http.client import HTTPSConnection
import ipaddress
import socket
import ssl
from urllib.parse import urlsplit, urlunsplit

MAX_PAGE = 1_500_000


class Text(HTMLParser):
    skip = {'script','style','noscript','svg','nav','footer','template','iframe'}
    boundaries = {'p','li','h1','h2','h3','h4','h5','h6','div','br','tr','section','article','title'}

    def __init__(self):
        super().__init__()
        self.parts = []
        self.hidden = 0

    def handle_starttag(self,tag,attrs):
        if tag in self.skip:
            self.hidden += 1
        if not self.hidden and tag in self.boundaries:
            self.parts.append('\n')

    def handle_endtag(self,tag):
        if tag in self.skip:
            self.hidden = max(0,self.hidden-1)
        if not self.hidden and tag in self.boundaries:
            self.parts.append('\n')

    def handle_data(self,data):
        if not self.hidden:
            self.parts.append(data)

    def text(self):
        return '\n'.join(' '.join(line.split()) for line in ''.join(self.parts).splitlines() if line.strip())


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


def read(url):
    host,target = address(url)
    conn = PublicConnection(host,timeout=12)
    try:
        conn.request('GET',target,headers={'Accept':'text/html, text/plain','User-Agent':runtime.USER_AGENT})
        response = conn.getresponse()
        if response.status!=200:
            raise ValueError(f'Page returned HTTP {response.status}. Redirects require a separate request.')
        kind = response.headers.get_content_type()
        if kind not in ('text/plain','text/html','application/xhtml+xml'):
            raise ValueError('Only text and HTML pages are supported.')
        raw = response.read(MAX_PAGE+1)
        if len(raw)>MAX_PAGE:
            raise ValueError('This page is too large to read.')
        body = raw.decode(response.headers.get_content_charset() or 'utf-8',errors='replace')
    finally:
        conn.close()
    if kind!='text/plain':
        parser = Text()
        parser.feed(body)
        parser.close()
        body = parser.text()
    if not body.strip():
        raise ValueError('No readable text was returned.')
    return url+'\n'+body.strip()

"""Small, display-independent helpers for the native chat view."""
from html import escape
import re
from urllib.parse import urlsplit


def transcript_text(log):
    """Keep every displayed turn, including original code, tool output and URLs."""
    return '\n\n'.join(f'{title}\n{text}' for title,text in log).replace('\x00','�')


def blocks(text):
    """Split replies into paragraphs, headings, lists and fenced code."""
    pending = []
    language = None
    for line in text.split('\n'):
        if line.lstrip().startswith('~~~') or line.lstrip().startswith(chr(96)*3):
            if language is None:
                if pending:
                    yield 'text', '\n'.join(pending), ''
                language = line.lstrip()[3:].strip()
            else:
                yield 'code', '\n'.join(pending), language
                language = None
            pending = []
        elif language is not None:
            pending.append(line)
        else:
            heading = re.match(r'^#{1,6}\s+(.+)', line)
            bullet = re.match(r'^(\s*)([-*+]|\d+[.)])\s+(.+)', line)
            if not line.strip() or heading or bullet:
                if pending:
                    yield 'text', '\n'.join(pending), ''
                    pending = []
                if heading:
                    yield 'heading',heading[1],''
                elif bullet:
                    marker = '•' if len(bullet[2]) == 1 else bullet[2]
                    yield 'list',bullet[1]+marker+'  '+bullet[3],''
            else:
                pending.append(line)
    if language is not None:
        yield 'code','\n'.join(pending),language
    elif pending:
        yield 'text','\n'.join(pending),''


def host(url):
    try:
        parsed = urlsplit(url)
        if parsed.scheme in ('http','https') and parsed.hostname and not parsed.username:
            return parsed.hostname
    except ValueError:
        pass
    return ''


def inline(text):
    # Only generated tags can reach Gtk.Label's markup parser.
    out = []
    pos = 0
    pattern = r'\*\*([^*\n]+)\*\*|\x60([^\x60\n]+)\x60|\[([^\]\n]+)\]\((https?://[^\s)]+)\)'
    for m in re.finditer(pattern, text):
        out.append(escape(text[pos:m.start()]))
        if m[1]:
            out.append('<b>'+escape(m[1])+'</b>')
        elif m[2]:
            out.append('<tt>'+escape(m[2])+'</tt>')
        elif host(m[4]):
            out.append('<a href="'+escape(m[4])+'">'+escape(m[3])+'</a>')
        else:
            out.append(escape(m[0]))
        pos = m.end()
    out.append(escape(text[pos:]))
    return ''.join(out)


def stories(text):
    for item in text.split('\n\n'):
        detail,_,url = item.rpartition('\n')
        if not host(url):
            yield item,'','',''
            continue
        lines = detail.split('\n')
        headline = lines.pop(0)
        stamp = lines.pop(0) if lines and lines[0].endswith(' UTC') else ''
        yield headline,stamp,'\n'.join(lines),url


def matches(log, query):
    needle = query.strip().casefold()
    return not needle or any(needle in text.casefold() for _,text in log)

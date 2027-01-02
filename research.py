"""Source selection and evidence checks shared by model and direct research."""
import re
import unicodedata
from urllib.parse import unquote,urlsplit

from presentation import host,stories

URL = re.compile(r"""(?<![\w/])https?://[^\s<>"\x60]+""",re.I)


def links(text):
    for m in URL.finditer(text):
        url = m[0].rstrip(".,;:!?'”’")
        for left,right in (('(',')'),('[',']'),('{','}')):
            if url.endswith(right):
                excess = min(url.count(right)-url.count(left),len(url)-len(url.rstrip(right)))
                if excess>0:
                    url = url[:-excess]
        if url:
            yield url


def words(text):
    folded = unicodedata.normalize('NFKC',text.casefold())
    return set(re.findall(r'[^\W_]+',folded))


def relevant(query,raw):
    """Rank results by overlap. Let the model assess less obvious matches."""
    terms = words(query)
    keep,seen = [],set()
    for title,stamp,description,url in stories(raw):
        if not url or not title or url in seen:
            continue
        seen.add(url)
        source = title+' '+unquote(url)+' '+description
        score = len(terms & words(source))
        if query.casefold() in source.casefold():
            score += 1
        if score:
            keep.append((score,'\n'.join(filter(None,(title,stamp,description,url)))))
    keep.sort(key=lambda p:p[0],reverse=True)
    return '\n\n'.join(record for _,record in keep)


def sources(receipts):
    """Pages actually opened take priority over search snippets."""
    pages,results = [],[]
    for task,result in receipts:
        if task['action']=='page':
            pages.append(task['url'])
        elif task['action']=='search':
            results.extend(url for *_,url in stories(result) if url)
    return list(dict.fromkeys(pages+results))


def citation(url):
    # The GTK inline Markdown parser treats a closing parenthesis as a delimiter.
    safe = url.replace('(','%28').replace(')','%29')
    return '['+host(url)+']('+safe+')'


def cite(answer,receipts):
    urls = sources(receipts)
    if not urls or any(']('+u+')' in answer or citation(u) in answer for u in urls):
        return answer
    return answer+'\n\n'+' · '.join(citation(u) for u in urls)


def unverified_link(answer,receipts):
    # Distinguish source-backed links from suggestions on every research turn.
    urls = set(links(answer))
    if not urls:
        return False
    known = set(sources(receipts))
    for task,body in receipts:
        if task['action']=='page':
            known.update(links(body))
    return bool({unquote(u) for u in urls}-{unquote(u) for u in known})

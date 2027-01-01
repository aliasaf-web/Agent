"""Source selection and evidence checks shared by model and direct research."""
import re
import unicodedata
from urllib.parse import unquote,urlsplit

from presentation import host,stories

URL = re.compile(r"""(?<![\w/])https?://[^\s<>"\x60]+""",re.I)
OFFLINE = re.compile(r"\b(?:do not|don't|never|without|avoid|no)\s+(?:\w+\s+){0,2}"
                     r"(?:visit|click|access|follow|open|read|fetch|load|brows|search|connect|internet|network|web)",re.I)
REFERENCE = re.compile(r'\b(?:read|visit|open|fetch|summari[sz]e|review|research|inspect|compare|explain|'
                       r'check|analyse|analyze|understand|install|download|according to|based on|'
                       r'from|about|look at|what|how|when|where|which|who|why|tell me)\b',re.I)
TEXT_ONLY = re.compile(r"\b(?:link to|hyperlink|format|print|echo|paste|quote|copy|shorten|encode|decode|"
                       r"rewrite|bookmark|replace|syntax)\b",re.I)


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


def offline(request):
    plain = URL.sub(' ',request).replace('’',"'")
    return bool(OFFLINE.search(plain) or (URL.search(request) and
                re.search(r'\b(?:phishing|suspicious|safe to (?:click|open|visit))\b',plain,re.I))
                or (URL.search(request) and TEXT_ONLY.search(plain)
                and not re.search(r'\b(?:visit|open|read|summari[sz]e|review|analyse|analyze)\b',plain,re.I)))


def targets(request):
    """Only consider links in this message, never URLs in previous replies or files."""
    plain = URL.sub(' ',request).replace('’',"'").strip()
    if offline(request) or re.search(r'(?:\x60{3}|~~~)',request):
        return []
    if re.search(r'\w',plain) and not REFERENCE.search(plain):
        return []
    return list(dict.fromkeys(links(request)))


def broader(request):
    return bool(re.search(r'\b(?:search (?:the )?(?:web|internet|online)|other sources|'
                          r'other sites|elsewhere|independent sources|cross.check|fact.check|'
                          r'alternatives|compare (?:with|against)|similar (?:sites|products|projects))\b',
                          URL.sub(' ',request),re.I))


# Remove common request wording before comparing words. Keep proper names,
# product numbers, short acronyms and text outside the Latin alphabet.
NOISE = set('''a an and are as at be by can could did do does for from have how i in is it its
latest me my of on online or please recent search show that the their this to today was web
what when where which who why will with would you your http https www com org net'''.split())


def words(text):
    folded = unicodedata.normalize('NFKC',text.casefold())
    return set(re.findall(r'[^\W_]+',folded))


def relevant(query,raw):
    """Keep actual source records with topical overlap, preserving provider order."""
    required = words(query)-NOISE
    if not required:
        required = words(query)
    keep,seen = [],set()
    for title,stamp,description,url in stories(raw):
        if not url or not title or url in seen:
            continue
        parts = urlsplit(url)
        source = title+' '+parts.hostname+' '+unquote(parts.path)+' '+description
        found = words(source)
        matches = required & found
        # Languages without whitespace can put the query inside a longer word.
        if not matches and any(len(t)>1 and not t.isascii() and t in source.casefold() for t in required):
            keep_match = True
        else:
            keep_match = len(matches) >= min(3,max(1,(len(required)+1)//2))
        if keep_match:
            seen.add(url)
            keep.append('\n'.join(filter(None,(title,stamp,description,url))))
    return '\n\n'.join(keep)


def sources(receipts):
    """Pages actually opened take priority over search snippets."""
    pages,results = [],[]
    for task,result in receipts:
        if task['action']=='page':
            pages.append(task['url'])
        elif task['action'] in ('search','news'):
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
    return answer+'\n\n'+' · '.join(citation(u) for u in urls[:3])


def unverified_link(answer,receipts):
    # During focused reading, downloads and other URLs must be present in a source.
    urls = set(links(answer))
    if not urls:
        return False
    known = set(sources(receipts))
    for task,body in receipts:
        if task['action']=='page':
            known.update(links(body))
    return bool(urls-known)


def contradicts_page(answer):
    return bool(re.search(
        r"\b(?:link|url|repository|repo|website|page|site|resource|project)\b.{0,65}?"
        r"\b(?:incorrect|invalid|broken|private|(?:no longer|not) (?:available|accessible|found)|"
        r"unavailable|does(?: not|n't) exist|cannot be found|could(?: not|n't) be found)\b|"
        r"\b(?:couldn't|can't|cannot|unable to|could not)\s+(?:directly )?(?:find|access|open|read|reach|browse)"
        r"\s+(?:the |this |your |that )?(?:\w+ ){0,2}(?:link|url|repository|repo|website|page|site)\b",
        answer.replace('’',"'"),re.I))

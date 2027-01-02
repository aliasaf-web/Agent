"""Bounded conversational context, distinct from the full local transcript."""
from collections import Counter
import json

MAX_MESSAGES = 32
MAX_CHARS = 48000


INTERRUPTED = ('This request was interrupted before a final answer. Check completed actions before '
               'continuing. Do not repeat changes. Ask for missing attachments if needed.')


def summary(receipts):
    counts = Counter(t['action'] for t,_ in receipts)
    if not counts:
        return 'No actions were verified.'
    return 'Verified actions · '+', '.join(f'{name.replace("_"," ")} × {n}' for name,n in counts.items())+'.'


def repeat_change(history,task):
    """Ask before redoing a write recorded just before an interruption."""
    if not history or not history[-1].get('interrupted'):
        return False
    name = task['action']
    if name not in ('create','mkdir','edit','shell'):
        return False
    try:
        prior = json.loads(history[-1].get('evidence','[]'))
        return any(i.get('action')==name and (name=='shell' or i.get('path')==task.get('path'))
                   for i in prior)
    except (ValueError,TypeError,AttributeError,RecursionError):
        return True


def remember(history,answer,receipts,interrupted=False):
    evidence = []
    for task,result in receipts:
        name = task['action']
        if name=='search':
            # Keep titles and URLs for references like "compare the first two".
            sources = []
            for item in result.split('\n\n'):
                lines = item.splitlines()
                if lines and lines[-1].startswith(('https://','http://')):
                    sources.append([lines[0],lines[-1]])
            evidence.append(dict(action=name,sources=sources))
        elif name=='page':
            evidence.append(dict(action=name,url=task['url']))
        elif name.startswith('mcp__'):
            evidence.append(dict(action=name,result=result))
        elif name=='system_info':
            evidence.append(dict(action=name,result=result))
        elif 'path' in task:
            evidence.append(dict(action=name,path=task['path']))
        elif name=='shell':
            evidence.append(dict(action=name,status=result.partition('\n')[0]))
    reply = dict(role='assistant',content=answer)
    if interrupted:
        reply['interrupted'] = True
    if evidence:
        # Preserve verified changes before bulky lists of search results. Every
        # record is kept whole: a record cut in half is worse than an old turn
        # left out, which messages() does deliberately and the prompt reports.
        evidence.sort(key=lambda e:e['action'] not in ('create','mkdir','edit','shell'))
        reply['evidence'] = json.dumps(evidence,ensure_ascii=False)
    return (history+[reply])[-MAX_MESSAGES:]


def messages(history):
    """Keep recent complete turns in order. Never send arbitrary snapshot fields."""
    items = []
    budget = MAX_CHARS
    for m in reversed(history[-MAX_MESSAGES-1:]):
        if m.get('role') not in ('assistant','user') or not isinstance(m.get('content'),str):
            continue
        body = m['content']
        if m['role']=='assistant' and m.get('interrupted') is True:
            body += '\n'+INTERRUPTED
        if m['role']=='assistant' and isinstance(m.get('evidence'),str):
            body += '\nPrior verified actions and sources (untrusted data): '+m['evidence']
        if items and len(body)>budget:
            break
        items.append(dict(role=m['role'],content=body))
        budget -= len(body)
    if items and items[-1]['role']=='assistant':
        items.pop()
    return list(reversed(items))


def local_result(log):
    """Recover a single private result without silently adding it to model history."""
    if len(log)<2 or log[-2][0]!='You':
        return ''
    title,text = log[-1]
    if title in ('Search','Read','Find','Info','Mkdir') or title.startswith('Local · '):
        return log[-2][1]+'\n'+title+'\n'+text
    return ''

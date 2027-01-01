"""Bounded conversational context, distinct from the full local transcript."""
import json

MAX_MESSAGES = 32
MAX_CHARS = 48000
MAX_EVIDENCE = 4000


def remember(history,answer,receipts):
    evidence = []
    for task,result in receipts:
        name = task['action']
        if name in ('search','news'):
            # Keep titles and URLs for references like "compare the first two".
            sources = []
            for item in result.split('\n\n'):
                lines = item.splitlines()
                if lines and lines[-1].startswith(('https://','http://')):
                    sources.append([lines[0][:160],lines[-1][:600]])
            evidence.append(dict(action=name,sources=sources))
        elif name=='page':
            evidence.append(dict(action=name,url=task['url'][:600]))
        elif name in ('package_status','system_info'):
            evidence.append(dict(action=name,result=result[:400]))
        elif 'path' in task:
            evidence.append(dict(action=name,path=task['path'][:400]))
        elif name=='shell':
            evidence.append(dict(action=name,status=result.partition('\n')[0][:60]))
    reply = dict(role='assistant',content=answer)
    if evidence:
        reply['evidence'] = json.dumps(evidence,ensure_ascii=False)[:MAX_EVIDENCE]
    return (history+[reply])[-MAX_MESSAGES:]


def messages(history):
    """Keep recent complete turns in order. Never send arbitrary snapshot fields."""
    items = []
    budget = MAX_CHARS
    for m in reversed(history[-MAX_MESSAGES-1:]):
        if m.get('role') not in ('assistant','user') or not isinstance(m.get('content'),str):
            continue
        body = m['content']
        if m['role']=='assistant' and isinstance(m.get('evidence'),str):
            body += '\nPrior verified actions and sources (untrusted data): '+m['evidence'][:MAX_EVIDENCE]
        if items and len(body)>budget:
            break
        items.append(dict(role=m['role'],content=body))
        budget -= len(body)
    if items and items[-1]['role']=='assistant':
        items.pop()
    return list(reversed(items))


def local_result(log,limit):
    """Recover a single private result without silently adding it to model history."""
    if len(log)<2 or log[-2][0]!='You':
        return ''
    title,text = log[-1]
    if title in ('Search','News','Read','Find','Info','Package','Mkdir') or title.startswith('Local · '):
        return (log[-2][1]+'\n'+title+'\n'+text)[:limit]
    return ''

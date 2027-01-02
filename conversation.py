"""Bounded conversational context, distinct from the full local transcript."""
from collections import Counter
import planning
import json



INTERRUPTED = ('This request was interrupted before a final answer. Check completed actions before '
               'continuing. Do not repeat changes. Ask for missing attachments if needed.')


def summary(receipts):
    counts = Counter(t['action'] for t,_ in receipts)
    if not counts:
        return 'No completed operations recorded.'
    return 'Completed tool calls · '+', '.join(f'{name.replace("_"," ")} × {n}' for name,n in counts.items())+'.'


def repeat_change(history,task):
    """Ask before redoing a write recorded just before an interruption."""
    if not history or not history[-1].get('interrupted'):
        return False
    name = task['action']
    if not planning.mutation(task) and not name.startswith('mcp__'):
        return False
    try:
        prior = json.loads(history[-1].get('evidence','[]'))
        return any(i.get('operation')==planning.signature(task) if 'operation' in i else
                   i.get('action')==name and (name=='shell' or i.get('path')==task.get('path'))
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
        else:
            item = dict(action=name)
            if name.startswith('mcp__'):
                item['status'] = 'tool returned a result'
            else:
                item.update({k:task[k] for k in ('path','to','name','change') if k in task})
                if name=='shell':
                    item['status'] = result.partition('\n')[0]
                    item['effect'] = 'command' if planning.mutation(task) else 'inspection'
                    if 'checks' in task:
                        item['checks'] = task['checks']
            if planning.mutation(task) or name.startswith('mcp__'):
                item['operation'] = planning.signature(task)
            evidence.append(item)
    reply = dict(role='assistant',content=answer)
    if interrupted:
        reply['interrupted'] = True
    if evidence:
        # Keep completed operation summaries distinct from large tool payloads.
        evidence.sort(key=lambda e:e['action'] not in ('create','mkdir','edit','shell'))
        reply['evidence'] = json.dumps(evidence,ensure_ascii=False)
    return history+[reply]


def public_evidence(raw):
    """Older chats may contain full external output. Do not forward those fields."""
    try:
        records = json.loads(raw)
    except (ValueError,TypeError,RecursionError):
        return ''
    if not isinstance(records,list):
        return ''
    fields = ('action','operation','status','effect','checks','path','to','change','name','sources','url')
    safe = []
    for row in records:
        if not isinstance(row,dict):
            continue
        safe.append({key:row[key] for key in fields if key in row})
    return json.dumps(safe,ensure_ascii=False)


def messages(history):
    """Keep complete exchanges. By default the provider receives the full conversation."""
    items = []
    for m in reversed(history):
        if m.get('role') not in ('assistant','user') or not isinstance(m.get('content'),str):
            continue
        body = m['content']
        if m['role']=='assistant' and m.get('interrupted') is True:
            body += '\n'+INTERRUPTED
        if m['role']=='assistant' and isinstance(m.get('evidence'),str):
            body += '\nPrior operations and sources (untrusted data): '+public_evidence(m['evidence'])
        items.append(dict(role=m['role'],content=body))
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

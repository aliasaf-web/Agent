"""On-demand local snapshots. Never persist credentials or permissions."""
from datetime import datetime
import json
import os
from pathlib import Path
import tempfile
from urllib.parse import urlsplit

DATA = Path(os.getenv('XDG_DATA_HOME') or Path.home()/'.local/share')/'aliasaf-agent'


def profile(url, model):
    u = urlsplit(url)
    if (not u.hostname or u.username is not None or u.query or u.fragment
            or not model or u.scheme not in ('http','https')):
        raise ValueError('Enter a model ID and base URL without credentials, query or fragment.')
    return dict(url=url,model=model)


def save(kind, data):
    folder = DATA/kind
    folder.mkdir(mode=0o700,parents=True,exist_ok=True)
    with tempfile.NamedTemporaryFile('w',dir=folder,delete=False,encoding='utf8') as f:
        json.dump(data,f)
    dest = folder/(datetime.now().strftime('%Y%m%d-%H%M%S-%f')+'.json')
    os.replace(f.name,dest)
    return dest


def items(kind):
    for path in sorted((DATA/kind).glob('*.json'),reverse=True):
        try:
            data = json.loads(path.read_text(encoding='utf8'))
            if kind == 'profiles':
                data = profile(data['url'],data['model'])
                title = data['model']+' · '+data['url']
            else:
                title = data['log'][0][1]
                if not isinstance(title,str):
                    continue
            yield path,title,data
        except (ValueError,KeyError,IndexError,TypeError,OSError):
            continue

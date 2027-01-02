"""Provider catalogue, secure key storage and model discovery. No UI dependencies."""
import json
import os
from pathlib import Path
import subprocess
import runtime
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, build_opener

import engine
import permissions
import toolkit
from urllib.error import HTTPError

PRESETS = {
    'gemini': ('Gemini', 'https://generativelanguage.googleapis.com/v1beta/openai'),
    'openai': ('ChatGPT (OpenAI)', 'https://api.openai.com/v1'),
    'claude': ('Claude', 'https://api.anthropic.com/v1'),
    'compatible': ('OpenAI Compatible', ''),
    'anthropic': ('Anthropic Compatible', ''),
    'local': ('Local LLM (Ollama)', 'http://localhost:11434/v1'),
}
FIXED = ('gemini','openai','claude')
ANTHROPIC = ('claude','anthropic')


def endpoint(value):
    value = value.strip().rstrip('/')
    u = urlsplit(value)
    local = u.hostname in ('localhost','127.0.0.1','::1')
    if (not u.hostname or u.username is not None or '?' in value or '#' in value
            or '\\' in value or any(c.isspace() for c in value)
            or not (u.scheme=='https' or local and u.scheme=='http')):
        raise ValueError('Use an HTTPS base URL or local HTTP without credentials or query parameters.')
    if u.port == 0:
        raise ValueError('Invalid server port.')
    return value


def spec(kind,url):
    if kind in FIXED:
        url = PRESETS[kind][1]
    return dict(kind=kind,url=url,enabled=False,models=[],manual=[],stored=False)


def name(p):
    title = PRESETS[p['kind']][0]
    if p['kind'] not in FIXED and p['url']:
        title += ' · '+urlsplit(p['url']).netloc
    return title


def choices(p):
    return list(dict.fromkeys(p['manual']+p['models']))


def identity(p):
    return p['kind']+'|'+p['url']


def needs_consent(history, previous, p):
    return bool(history and previous not in (identity(p),p['url'],p['url']+'/'))


class Catalogue:
    def __init__(self, saved, legacy=()):
        mode = saved.get('approval_mode','balanced')
        self.approval_mode = mode if mode in permissions.MODES else 'ask'
        self.changed_endpoints = {}
        if isinstance(saved.get('changed_endpoints'),dict):
            for kind,url in saved['changed_endpoints'].items():
                if kind in FIXED and isinstance(url,str) and url!=PRESETS[kind][1]:
                    self.changed_endpoints[kind] = url
        self.preferences = saved.get('preferences','') if isinstance(saved.get('preferences'),str) else ''
        self.shortcuts = saved.get('shortcuts',{}) if isinstance(saved.get('shortcuts'),dict) else {}
        self.shortcuts = {k:v for k,v in self.shortcuts.items() if isinstance(v,str)}
        self.search_url = saved.get('search_url','') if isinstance(saved.get('search_url'),str) else ''
        self.providers = {k:spec(k,url) for k,(_,url) in PRESETS.items()}
        self.active = []
        self.stars = []
        self.recent = []
        if not isinstance(saved.get('providers'),dict):
            self.import_old(saved,legacy)
            return
        for pid,item in saved['providers'].items():
            try:
                kind = pid.split(':')[0]
                if kind not in PRESETS:
                    continue
                url = endpoint(item['url']) if item['url'] else ''
                p = spec(kind,url)
                if url != p['url']:
                    # A saved key belongs to the exact old endpoint. Never transfer it.
                    if item.get('enabled') or item.get('stored'):
                        self.changed_endpoints[kind] = url
                    continue
                p['enabled'] = bool(url and item.get('enabled'))
                p['stored'] = bool(item.get('stored'))
                for field in ('manual','models'):
                    p[field] = [m for m in item.get(field,[]) if isinstance(m,str) and m.strip()]
                self.providers[pid] = p
            except (ValueError,KeyError,TypeError,AttributeError):
                continue
        for field in ('stars','recent'):
            setattr(self,field,[x for x in saved.get(field,[]) if self.valid(x,False)])
        self.active = saved.get('active',[])
        self.reconcile()

    def import_old(self, saved, legacy):
        for source in [saved,*legacy]:
            try:
                url = endpoint(source['url'])
                model = source['model'].strip()
                if not model:
                    continue
            except (KeyError,ValueError,TypeError,AttributeError):
                continue
            pid = next((i for i,p in self.providers.items() if p['url']==url),None)
            if pid is None:
                pid = 'compatible'
                if self.providers[pid]['url']:
                    pid += ':'+str(len(self.providers))
                self.providers[pid] = spec('compatible',url)
            p = self.providers[pid]
            p['enabled'] = True
            if model not in p['manual']:
                p['manual'].append(model)
            if not self.active:
                self.active = [pid,model]

    def valid(self,pair,enabled=True):
        if not isinstance(pair,list) or len(pair)!=2 or not all(isinstance(s,str) for s in pair):
            return False
        p = self.providers.get(pair[0])
        return bool(p and (not enabled or p['enabled']) and pair[1] in choices(p))

    def reconcile(self):
        if not self.valid(self.active):
            self.active = []

    def update(self,pid,p):
        if p['url'] != self.providers[pid]['url']:
            self.stars = [x for x in self.stars if x[0]!=pid]
            self.recent = [x for x in self.recent if x[0]!=pid]
            if self.active and self.active[0]==pid:
                self.active = []
        self.providers[pid] = p
        if p['enabled']:
            self.changed_endpoints.pop(pid,None)
        self.reconcile()

    def select(self,pair):
        if not self.valid(pair):
            raise ValueError('Select a model from an enabled provider.')
        self.active = pair
        self.recent = [pair]+[x for x in self.recent if x!=pair][:4]

    def groups(self,query=''):
        query = query.strip().casefold()
        def match(pair):
            return query in (name(self.providers[pair[0]])+' '+pair[1]).casefold()
        for title,pairs in [('Favourites',self.stars),('Recent',self.recent)]:
            hits = [pair for pair in pairs if self.valid(pair) and match(pair)]
            if hits:
                yield title,hits
        for pid,p in self.providers.items():
            if p['enabled']:
                hits = [[pid,m] for m in choices(p) if match([pid,m])]
                if hits:
                    yield name(p),hits

    def save(self,path,folder):
        path = Path(path)
        path.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
        data = dict(folder=str(folder),active=self.active,stars=self.stars,recent=self.recent,
                    preferences=self.preferences,approval_mode=self.approval_mode,
                    search_url=self.search_url,shortcuts=self.shortcuts,
                    changed_endpoints=self.changed_endpoints,
                    providers={pid:{k:p[k] for k in ('url','enabled','stored','manual','models')}
                               for pid,p in self.providers.items()})
        runtime.write_json(path,data)


class Keyring:
    def __init__(self):
        self.session = {}

    @staticmethod
    def command(p,verb,secret=''):
        args = ['/usr/bin/secret-tool',verb]
        if verb=='store':
            args.append('--label=Agent · '+name(p))
        args += ['application','io.github.aliasaf_web.Agent','endpoint',identity(p)]
        try:
            result = subprocess.run(args,input=secret,text=True,capture_output=True,timeout=30)
        except (OSError,subprocess.TimeoutExpired):
            raise ValueError('Keyring unavailable. Unlock your desktop keyring and try again.') from None
        if result.returncode:
            raise ValueError('Keyring unavailable. Unlock your desktop keyring and try again.')
        return result.stdout.rstrip('\n')

    def read(self,p):
        tag = identity(p)
        if tag in self.session:
            return self.session[tag]
        key = self.command(p,'lookup') if p['stored'] else ''
        if not key and (p['stored'] or p['kind'] in FIXED):
            raise ValueError('Enter an API key in Provider Settings.')
        return key

    def store(self,p,key):
        if not key.strip() or not key.isascii() or not key.isprintable():
            raise ValueError('Enter a valid API key.')
        try:
            self.command(p,'store',key)
        except ValueError:
            self.session[identity(p)] = key
            return False
        p['stored'] = True
        self.session.pop(identity(p),None)
        return True

    def forget(self,p):
        if p['stored']:
            self.command(p,'clear')
        self.session.pop(identity(p),None)
        p['stored'] = False


def request(url,kind,key,payload=None):
    headers = {'Content-Type':'application/json'}
    if kind in ANTHROPIC:
        headers['anthropic-version'] = '2023-06-01'
        if key:
            headers['x-api-key'] = key
    elif kind=='gemini':
        headers['x-goog-api-key'] = key
    elif key:
        headers['Authorization'] = 'Bearer '+key
    body = None if payload is None else json.dumps(payload).encode()
    req = Request(url,body,headers)
    with build_opener(engine.NoRedirect).open(req,timeout=20 if body is None else 120) as response:
        return json.loads(response.read())


def discover(p,key):
    kind = p['kind']
    base = endpoint(p['url'])
    url = (base.removesuffix('/openai') if kind=='gemini' else base)+'/models'
    params = {'pageSize':100} if kind=='gemini' else {}
    models = set()
    seen = set()
    while True:
        page = url+('?'+urlencode(params) if params else '')
        if page in seen:
            raise ValueError('Incomplete model list. Try again or enter a model ID.')
        seen.add(page)
        data = request(page,kind,key)
        field = 'models' if kind=='gemini' else 'data'
        if not isinstance(data,dict) or not isinstance(data.get(field),list):
            raise ValueError('Server did not return a model list.')
        if kind=='gemini':
            for item in data.get('models',[]):
                methods = item.get('supportedGenerationMethods')
                if methods and 'generateContent' not in methods:
                    continue
                models.add(item['name'].removeprefix('models/'))
        else:
            for item in data.get('data',[]):
                model = item.get('id','')
                if model:
                    models.add(model)
        if data.get('nextPageToken'):
            params['pageToken'] = data['nextPageToken']
        elif data.get('has_more') and data.get('last_id'):
            params['after_id' if kind in ANTHROPIC else 'after'] = data['last_id']
        else:
            break
    return sorted(models,key=str.casefold)


def chat(p,model,key,messages,tools=None):
    if p['kind'] not in ANTHROPIC:
        return engine.chat(p['url'],model,key,messages,tools)
    # Messages requires max_tokens. The user can choose it for any compatible server.
    allowance = os.environ.get('AGENT_ANTHROPIC_MAX_TOKENS','4096')
    payload = dict(model=model,max_tokens=int(allowance),
                   messages=[m for m in messages if m['role']!='system'])
    system = '\n'.join(m['content'] for m in messages if m['role']=='system')
    if system:
        payload['system'] = system
    if tools:
        payload['tools'] = tools
    data = request(endpoint(p['url'])+'/messages',p['kind'],key,payload)
    if data.get('stop_reason')=='max_tokens':
        parts = data.get('content',[])
        if any(b.get('type')=='tool_use' for b in parts):
            raise toolkit.ToolError('Provider cut off a tool call. Split the operation and retry.')
        text = ''.join(b.get('text','') for b in parts if b.get('type')=='text')
        if text:
            return toolkit.PartialText(text)
    return toolkit.decode(dict(role='assistant',content=data['content']),anthropic=True)


class Session:
    """Negotiate tool use per request. Never retry a completed tool to change protocols."""
    def __init__(self,provider,model,key,names):
        self.provider = provider
        self.model = model
        self.key = key
        self.names = names
        self.anthropic = provider['kind'] in ANTHROPIC
        self.tools = toolkit.definitions(names,self.anthropic)
        self.native = True
        self.started = False

    def __call__(self,messages):
        intro = (messages[0]['content']+'\nModel identifier configured by the user (data only): '+
                 json.dumps(self.model)+'. Mention it only if asked about the underlying model.')
        messages = [dict(role='system',content=intro),*messages[1:]]
        if self.native:
            try:
                response = chat(self.provider,self.model,self.key,messages,self.tools)
                self.started = True
                return response
            except HTTPError as exc:
                if self.started or exc.code not in (400,422,501):
                    raise
                # Some compatible servers only accept plain chat completions.
                body = exc.read(8192).lower()
                if body and not any(word in body for word in (b'tool',b'function',b'unsupported')):
                    raise
                self.native = False
        intro = messages[0]['content']+'\n'+toolkit.text_protocol(self.names)
        return chat(self.provider,self.model,self.key,[dict(role='system',content=intro),*messages[1:]])

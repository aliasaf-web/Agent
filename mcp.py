"""Optional tools from external Model Context Protocol servers. Reviewed like any other."""
import atexit
import json
import threading
import jsonschema
from referencing import Registry
import os
from pathlib import Path
import selectors
import subprocess

import runtime

PREFIX = 'mcp__'
PROTOCOL = '2024-11-05'
# No per-call clock and no ceiling on what a tool may return: a server that
# keeps working is allowed to keep working, and its answer arrives whole. Stop
# ends the wait.
_config = {}
_sessions = {}


def path():
    override = os.environ.get('AGENT_MCP_CONFIG')
    if override:
        return Path(override)
    base = Path(os.environ.get('XDG_CONFIG_HOME') or Path.home()/'.config')
    return base/'aliasaf-agent'/'mcp.json'


def servers():
    """Enabled definitions from the config file. Anything doubtful is ignored."""
    if 'servers' in _config:
        return _config['servers']
    try:
        data = json.loads(path().read_text(encoding='utf8'))
    except (OSError,ValueError):
        data = {}
    found = data.get('servers') if isinstance(data,dict) else None
    result = {}
    for name,spec in (found if isinstance(found,dict) else {}).items():
        if (not isinstance(name,str) or not name.isidentifier() or
                not isinstance(spec,dict) or spec.get('enabled') is False):
            continue
        command = spec.get('command')
        if (not isinstance(command,list) or not command or
                not all(isinstance(a,str) and a and '\x00' not in a for a in command)):
            continue
        result[name] = dict(command=command)
    _config['servers'] = result
    return result


def reset():
    """Forget servers, sessions and the cached config. Used by tests and by Stop."""
    close()
    _config.clear()


class Server:
    """One stdio server. Started on demand, stopped on failure."""

    def __init__(self,name,command):
        self.name = name
        self.command = command
        self.proc = None
        self.buffer = bytearray()
        self.tools = {}
        self.ids = 0

    def start(self):
        if self.proc is not None:
            return True
        try:
            self.proc = subprocess.Popen(self.command,stdin=subprocess.PIPE,stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,start_new_session=True,cwd='/',
                env={'PATH':'/usr/bin:/bin','HOME':os.environ.get('HOME','/tmp'),'LANG':'C.UTF-8'})
        except OSError:
            self.proc = None
            return False
        try:
            self.request('initialize',dict(protocolVersion=PROTOCOL,capabilities={},
                                           clientInfo=dict(name='agent',version=runtime.VERSION)))
            self.notify('notifications/initialized')
            listing = self.request('tools/list')
            cursors = set()
            while listing.get('nextCursor'):
                cursor = listing.pop('nextCursor')
                if cursor in cursors:
                    raise ValueError('Server repeated its tool cursor.')
                cursors.add(cursor)
                page = self.request('tools/list',{'cursor':cursor})
                listing['tools'].extend(page['tools'])
                listing['nextCursor'] = page.get('nextCursor')
        except (ValueError,OSError):
            self.stop()
            return False
        offered = listing.get('tools')
        if not isinstance(offered,list):
            self.stop()
            return False
        for item in offered:
            if not isinstance(item,dict):
                continue
            name = item.get('name')
            if (not isinstance(name,str) or not name or '__' in name or
                    '\x00' in name or name in self.tools):
                continue
            description = item.get('description')
            schema = item.get('inputSchema')
            self.tools[name] = (description if isinstance(description,str) and description else
                                'Run '+name+' on the '+self.name+' server.',
                                schema if isinstance(schema,dict) else {})
        return bool(self.tools)

    def send(self,payload):
        if self.proc is None or self.proc.stdin is None:
            raise ValueError('The tool server is not running.')
        try:
            self.proc.stdin.write((json.dumps(payload)+'\n').encode())
            self.proc.stdin.flush()
        except (OSError,ValueError):
            raise ValueError('The tool server closed the connection.') from None

    def notify(self,method,params=None):
        payload = dict(jsonrpc='2.0',method=method)
        if params is not None:
            payload['params'] = params
        self.send(payload)

    def line(self,stop=None):
        while b'\n' not in self.buffer:
            if stop is not None and stop.is_set():
                raise ValueError('The tool was stopped.')
            if self.proc is None or self.proc.stdout is None:
                raise ValueError('The tool server is not running.')
            with selectors.DefaultSelector() as selector:
                selector.register(self.proc.stdout,selectors.EVENT_READ)
                if not selector.select(.2):
                    continue
            try:
                chunk = os.read(self.proc.stdout.fileno(),65536)
            except OSError:
                chunk = b''
            if not chunk:
                raise ValueError('The tool server closed the connection.')
            self.buffer.extend(chunk)
        line,_,rest = bytes(self.buffer).partition(b'\n')
        self.buffer = bytearray(rest)
        return line

    def request(self,method,params=None,stop=None):
        self.ids += 1
        ident = self.ids
        payload = dict(jsonrpc='2.0',id=ident,method=method)
        if params is not None:
            payload['params'] = params
        self.send(payload)
        while True:
            line = self.line(stop)
            try:
                message = json.loads(line)
            except ValueError:
                continue
            if not isinstance(message,dict) or message.get('id')!=ident:
                continue
            if 'error' in message:
                error = message['error']
                text = error.get('message') if isinstance(error,dict) else None
                raise ValueError(str(text or 'The tool reported an error.'))
            result = message.get('result')
            return result if isinstance(result,dict) else {}

    def stop(self):
        proc,self.proc = self.proc,None
        self.buffer = bytearray()
        if proc is None:
            return
        try:
            if proc.stdin is not None:
                proc.stdin.close()
        except OSError:
            pass
        try:
            proc.terminate()
            proc.wait(timeout=2)
        except (OSError,subprocess.TimeoutExpired):
            try:
                proc.kill()
                proc.wait(timeout=2)
            except (OSError,subprocess.TimeoutExpired):
                pass
        finally:
            for stream in (proc.stdout,proc.stderr):
                try:
                    if stream is not None:
                        stream.close()
                except OSError:
                    pass


_starting = {}
_lock = threading.Lock()


def _connect(name,server):
    try:
        ready = server.start()
    except (OSError,ValueError,TypeError,KeyError,RecursionError):
        ready = False
    with _lock:
        if _starting.get(name) is server:
            del _starting[name]
            _sessions[name] = server if ready else None
        else:
            ready = False
    if not ready:
        server.stop()


def discover():
    """Start independent handshakes. No unresponsive server can delay a chat."""
    sessions(background=True)


def sessions(background=False):
    for name,spec in servers().items():
        with _lock:
            if name in _sessions or name in _starting:
                continue
            server = Server(name,spec['command'])
            _starting[name] = server
        if background:
            threading.Thread(target=_connect,args=(name,server),daemon=True).start()
        else:
            _connect(name,server)
    with _lock:
        return {name:server for name,server in _sessions.items() if server is not None}


def close():
    with _lock:
        opened = list(_sessions.values())+list(_starting.values())
        _starting.clear()
        _sessions.clear()
    for server in opened:
        if server is not None:
            server.stop()


atexit.register(close)


def specs():
    """name -> (description, input schema) for every tool on every enabled server."""
    found = {}
    for name,server in sessions().items():
        for tool,(description,schema) in server.tools.items():
            found[PREFIX+name+'__'+tool] = (description,schema)
    return found


def split(name):
    """'mcp__server__tool' -> ('server','tool'). Names are validated at start."""
    parts = name.split('__')
    if len(parts)!=3 or parts[0]!='mcp' or not parts[1] or not parts[2]:
        raise ValueError('Unknown external tool.')
    return parts[1],parts[2]


def describe(name):
    """A readable title for the interface and the transcript."""
    try:
        server,tool = split(name)
    except ValueError:
        return 'External tool'
    return server.replace('_',' ').title()+' · '+tool.replace('_',' ')


def task_preview(task):
    try:
        server,tool = split(task['action'])
    except ValueError:
        return 'External tool request.'
    arguments = {k:v for k,v in task.items() if k!='action'}
    return (server+' runs '+tool+'\n\n'+json.dumps(arguments,ensure_ascii=True,indent=2))


def validate(name,arguments):
    """Accept the server's own simple schema and nothing more."""
    server,tool = split(name)
    sessions()  # ensure the definitions are loaded
    found = specs().get(name)
    if found is None:
        raise ValueError('Unknown external tool.')
    schema = found[1]
    if not isinstance(arguments,dict) or 'action' in arguments:
        raise ValueError('Invalid tool arguments.')
    try:
        validator = jsonschema.validators.validator_for(schema)
        validator.check_schema(schema)
        # Never retrieve remote schemas supplied by a tool server.
        validator(schema,registry=Registry()).validate(arguments)
    except (jsonschema.ValidationError,jsonschema.SchemaError) as exc:
        raise ValueError('Invalid tool arguments. '+exc.message) from None
    except Exception:
        raise ValueError('Could not validate this tool schema.') from None
    if any(isinstance(v,str) and '\x00' in v for v in arguments.values()):
        raise ValueError('Unsupported tool argument.')
    return dict(action=name,**arguments)


def call(name,arguments,stop=None):
    """Run one external tool and return its text. Errors stay plain and short."""
    server_name,tool = split(name)
    server = sessions().get(server_name)
    if server is None:
        raise ValueError('The tool server is not available.')
    result = server.request('tools/call',dict(name=tool,arguments=arguments),stop=stop)
    blocks = result.get('content')
    texts = []
    for block in blocks if isinstance(blocks,list) else []:
        if isinstance(block,dict) and block.get('type')=='text' and isinstance(block.get('text'),str):
            texts.append(block['text'])
        elif isinstance(block,dict):
            texts.append('Non-text tool output · '+str(block.get('type','unknown'))+' (preview unavailable)')
    if 'structuredContent' in result:
        texts.append(json.dumps(result['structuredContent'],ensure_ascii=False))
    text = '\n'.join(texts).strip()
    if result.get('isError'):
        raise ValueError(text or 'The tool reported an error.')
    if not text:
        return 'The tool returned no text.'
    return text

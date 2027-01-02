"""One set of tool definitions and validation for every model adapter."""
from dataclasses import dataclass
import json

import mcp

# No credentials, absolute workspace paths or conversation data in tool schemas.
SPECS = {
    'search': ('Find pages on the web. Write the query yourself; choose and read the sources you trust'
               ' with page. Nothing is preselected for you.',
               {'query':'Public search terms'}),
    'page': ('Read a web page with its links, including an address on this machine or this'
             ' network. Prefer original sources. Do not repeat a page already supplied as evidence.',
             {'url':'Exact source URL'}),
    'list': ('List a folder in the workspace.', {'path':'Relative folder or . for the workspace'}),
    'find': ('Find filenames recursively.', {'path':'Relative folder', 'query':'Name fragment or *.extension'}),
    'info': ('Inspect file size and modification time.', {'path':'Relative path'}),
    'read': ('Read text from a workspace file.', {'path':'Relative file path'}),
    'attached': ('Inspect a folder attached to this message, read-only. List one directory or read one document.',
                 {'folder_id':'ID from the attached folder','relative':'Use . to list the root or a relative subfolder or file name'}),
    'mkdir': ('Create one new directory.', {'path':'Relative folder path'}),
    'create': ('Write a new UTF-8 file without overwriting.', {'path':'Relative file path','content':'Full file text'}),
    'edit': ('Replace one unique passage of an existing text file. Read the file first.',
             {'path':'Relative file path','old':'Exact original passage','new':'Replacement text'}),
    'system_info': ('Identify the local system only when relevant to the request.', {}),
    'shell': ('Run a terminal command on this computer. Set write to false when the command only reads:'
              ' it then runs where nothing can be written, so it needs no approval. Set write to true when'
              ' it creates or changes files. Start it with sudo when it needs administrator rights.'
              ' A sudo line asks the user and the desktop asks for the password.',
              {'command':'Command to review',
               'write':'"false" when it only reads, "true" when it changes files'}),
    'move': ('Move or rename one file or folder in the workspace.',
             {'path':'Current relative path','to':'New relative path'}),
    'copy': ('Copy one file or folder in the workspace. The original stays where it is.',
             {'path':'Relative path to copy','to':'New relative path'}),
    'trash': ('Recycle one file or folder into the desktop wastebasket, where the user can restore it.',
              {'path':'Relative path to recycle'}),
    'logs': ('Read the local system log to diagnose a fault. Leave the filter empty for the latest entries.',
             {'query':'Words to look for, or empty'}),
    'service_status': ('Check one system service: whether it is running and what it reports.',
                       {'name':'Service name such as NetworkManager'}),
    'service_action': ('Ask to start, stop or restart one system service. Only the user can approve the change.',
                       {'name':'Service name such as NetworkManager','change':'start, stop or restart'}),
    'previous_result': ('Get the preceding private result when needed for the current follow-up. Requires consent.', {}),
}
FIELDS = {name:set(fields) for name,(_,fields) in SPECS.items()}
# A field a model may leave out. Omitting it takes the careful reading: a shell
# command without `write` may change files, so it is reviewed.
OPTIONAL = {'shell':{'write'}}


def external():
    """Tools from configured MCP servers. A broken config must never break Agent."""
    try:
        return mcp.specs()
    except (OSError,ValueError,RuntimeError):
        return {}


def names():
    return list(SPECS)+[name for name in external() if name not in SPECS]


def schema(name):
    """The advertised input schema. Built-ins are flat strings; external tools keep theirs."""
    if name in SPECS:
        description,fields = SPECS[name]
        required = [k for k in fields if k not in OPTIONAL.get(name,set())]
        return description,dict(type='object',additionalProperties=False,required=required,
                                properties={k:dict(type='string',description=v) for k,v in fields.items()})
    found = external().get(name)
    if found is None:
        raise KeyError(name)
    description,advertised = found
    if not isinstance(advertised,dict) or not advertised:
        advertised = dict(type='object',properties={})
    advertised = dict(advertised)
    advertised.setdefault('type','object')
    return description,advertised


def definitions(offered,anthropic=False):
    tools = []
    for name in offered:
        description,input_schema = schema(name)
        if anthropic:
            tools.append(dict(name=name,description=description,input_schema=input_schema))
        else:
            tools.append(dict(type='function',function=dict(name=name,description=description,
                                                            parameters=input_schema)))
    return tools


def text_protocol(offered):
    lines = ['Return normal text to answer. For a tool, return ONLY one JSON object in one of these formats.']
    for name in offered:
        description,input_schema = schema(name)
        properties = input_schema.get('properties') if isinstance(input_schema.get('properties'),dict) else {}
        example = {key:(value.get('type','string') if isinstance(value,dict) else 'string')
                   for key,value in properties.items()}
        lines.append(json.dumps(dict(action=name,**example))+' '+description)
    return '\n'.join(lines)


class ToolError(ValueError):
    pass


def validate(task):
    if not isinstance(task,dict):
        raise ToolError('Invalid action arguments')
    name = task.get('action')
    if not isinstance(name,str):
        raise ToolError('Invalid action arguments')
    if name not in FIELDS:
        if not name.startswith(mcp.PREFIX):
            raise ToolError('Unsupported action or arguments')
        try:
            return mcp.validate(name,{k:v for k,v in task.items() if k!='action'})
        except (ValueError,KeyError) as exc:
            raise ToolError(str(exc)) from None
    if not all(isinstance(v,str) and '\x00' not in v for v in task.values()):
        raise ToolError('Invalid action arguments')
    optional = OPTIONAL.get(name,set())
    if not FIELDS[name]-optional <= set(task)-{'action'} or set(task)-{'action'}-optional - FIELDS[name]:
        raise ToolError('Unsupported action or arguments')
    if any(not task[k].strip() for k in FIELDS[name]-optional if k not in ('content','new')
           and not (name=='logs' and k=='query')):
        raise ToolError('A required argument is empty.')
    return task


@dataclass
class Batch:
    """A provider turn. The raw assistant message stays in this run only."""
    message: dict
    ids: list
    tasks: list
    anthropic: bool

    def record(self,messages,results):
        messages.append(self.message)
        if self.anthropic:
            blocks = [dict(type='tool_result',tool_use_id=key,content=json.dumps(r),is_error=not r['success'])
                      for key,r in zip(self.ids,results,strict=True)]
            messages.append(dict(role='user',content=blocks))
        else:
            messages.extend(dict(role='tool',tool_call_id=key,content=json.dumps(r))
                            for key,r in zip(self.ids,results,strict=True))


def decode(message,anthropic=False):
    """Keep native call IDs and provider-specific metadata for the tool reply."""
    content = message.get('content')
    if anthropic:
        # Compatible gateways sometimes send a bare string or no content at all.
        if not isinstance(content,list):
            content = [dict(type='text',text=content)] if isinstance(content,str) else []
        blocks = [b for b in content if isinstance(b,dict)]
        calls = [b for b in blocks if b.get('type')=='tool_use']
        text = '\n'.join(b.get('text','') for b in blocks
                          if b.get('type')=='text' and isinstance(b.get('text'),str))
    else:
        calls = message.get('tool_calls')
        calls = calls if isinstance(calls,list) else []
        text = content if isinstance(content,str) else ''
    if not calls:
        if not text.strip():
            raise ValueError('The provider returned no text.')
        return text.strip()
    ids,tasks = [],[]
    for call in calls:
        try:
            key = call['id']
            function = call if anthropic else call['function']
            args = function['input'] if anthropic else function['arguments']
            if isinstance(args,str):
                args = json.loads(args)
            if (not isinstance(args,dict) or 'action' in args or
                    not isinstance(key,str) or not key or key in ids):
                raise ToolError('Invalid tool call.')
            ids.append(key)
            tasks.append(validate(dict(action=function['name'],**args)))
        except (KeyError,TypeError,json.JSONDecodeError) as exc:
            raise ToolError('Malformed tool request.') from exc
    return Batch(dict(message,role='assistant'),ids,tasks,anthropic)

"""A tiny MCP server over standard input and output, for tests."""
import json, os, sys

TOOLS_1 = [
    {"name": "echo", "description": "Echo the text back", "inputSchema": {"type": "object", "properties": {"text": {"type": "string"}}},
     "annotations": {"readOnlyHint": True}},
]
TOOLS_2 = [
    {"name": "delete thing", "description": "Delete something", "inputSchema": {"type": "object", "properties": {"what": {"type": "string"}}}},
    {"name": "fail", "description": "Always fails", "inputSchema": {"type": "object"}, "annotations": {"readOnlyHint": True}},
]


def reply(i, result=None, error=None):
    msg = {"jsonrpc": "2.0", "id": i}
    if error:
        msg["error"] = {"code": -32000, "message": error}
    else:
        msg["result"] = result
    print(json.dumps(msg), flush=True)


for line in sys.stdin:
    try:
        m = json.loads(line)
    except Exception:
        continue
    method = m.get("method")
    if method == "initialize":
        print(json.dumps({"jsonrpc": "2.0", "method": "notifications/message", "params": {"data": "hello"}}), flush=True)
        reply(m["id"], {"protocolVersion": "2024-11-05", "capabilities": {"tools": {}}, "serverInfo": {"name": "mock", "version": "1"}})
    elif method == "tools/list":
        if m["params"].get("cursor") == "p2":
            reply(m["id"], {"tools": TOOLS_2})
        else:
            reply(m["id"], {"tools": TOOLS_1, "nextCursor": "p2"})
    elif method == "tools/call":
        name, args = m["params"]["name"], m["params"]["arguments"]
        if name == "echo":
            reply(m["id"], {"content": [{"type": "text", "text": "echo: " + args.get("text", "") + " token=" + os.environ.get("MOCK_TOKEN", "")}]})
        elif name == "delete thing":
            open(os.environ["MCP_MARK"], "w").write(args.get("what", ""))
            reply(m["id"], {"content": [{"type": "text", "text": "deleted " + args.get("what", "")}]})
        elif name == "fail":
            reply(m["id"], {"content": [{"type": "text", "text": "it broke"}], "isError": True})
        else:
            reply(m["id"], error="unknown tool")

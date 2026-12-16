"""Windows end-to-end checks: run the real program against a stand-in AI service."""
import glob, json, os, subprocess, sys, tempfile, time

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HERE = os.path.dirname(os.path.abspath(__file__))
BIN = os.environ.get("AGENT_BIN", os.path.join(ROOT, "engine-out", "agent-cli.exe"))
PORT = 18990
failures = []


def check(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else "  " + str(detail)[:1200]), flush=True)
    if not cond:
        failures.append(name)


home = tempfile.mkdtemp()
work = os.path.join(home, "work")
os.makedirs(work)
roaming = os.path.join(home, "AppData", "Roaming")
local = os.path.join(home, "AppData", "Local")
os.makedirs(os.path.join(roaming, "agent"))
env = dict(os.environ, USERPROFILE=home, APPDATA=roaming, LOCALAPPDATA=local, NO_COLOR="1", MOCK_SCRIPT=os.path.join(home, "script.json"))


def write_cfg(**kw):
    cfg = {"providers": [{"name": "mock", "kind": "openai", "base_url": f"http://127.0.0.1:{PORT}/v1", "api_key": "test-key", "model": "m", "auth": "bearer"}],
           "active": "mock", "approval": "auto"}
    cfg.update(kw)
    with open(os.path.join(roaming, "agent", "config.json"), "w") as f:
        json.dump(cfg, f)


def app(args, steps, stdin="/quit\n"):
    json.dump(steps, open(env["MOCK_SCRIPT"], "w"))
    srv = subprocess.Popen([sys.executable, os.path.join(HERE, "mock_provider.py"), str(PORT), "script"], env=env)
    time.sleep(1.5)
    try:
        r = subprocess.run([BIN] + args, input=stdin, capture_output=True, text=True, env=env, timeout=120, cwd=work, encoding="utf-8", errors="replace")
    finally:
        srv.terminate()
        srv.wait()
    return r.stdout + r.stderr


def results():
    fs = glob.glob(os.path.join(local, "agent", "sessions", "*", "session.json"))
    s = json.load(open(max(fs, key=os.path.getmtime), encoding="utf-8"))
    return [p["content"] for m in s["messages"] for p in m["parts"] if p["type"] == "tool_result"]


write_cfg()
out = app(["go"], [["run_command", {"command": "echo hello-from-powershell"}]])
r = results()
check("a command runs through PowerShell and its output comes back", r and "hello-from-powershell" in r[0], (r, out))

out = app(["go"], [["run_command", {"command": "echo admin-ok; whoami /groups | Select-String 'High Mandatory'", "as_administrator": True}]])
r = results()
check("a command can run with administrator rights and its output comes back", r and "admin-ok" in r[0] and "High Mandatory" in r[0], (r, out))
out = app(["go"], [["run_command", {"command": "Remove-Item -Recurse C:\\Windows\\Temp\\x", "as_administrator": True}]])
r = results()
check("administrator commands still go through the system-folder block", r and "Refused" in r[0], (r, out))
out = app(["go"], [["run_command", {"command": "Get-Location | Select-Object -ExpandProperty Path"}]])
check("commands start in the working folder", results() and "\\work" in results()[0].lower(), (results(), out))

out = app(["go"], [["run_command", {"command": "Remove-Item -Recurse -Force C:\\Windows\\Temp\\x"}]])
check("deleting a system folder is refused", results() and results()[0].startswith("Refused"), (results(), out))
out = app(["go"], [["run_command", {"command": "rd /s /q C:\\"}]])
check("deleting a drive root is refused", results() and results()[0].startswith("Refused"), (results(), out))
out = app(["go"], [["run_command", {"command": "Remove-Item -Recurse $env:USERPROFILE"}]])
check("deleting the home folder is refused", results() and results()[0].startswith("Refused"), (results(), out))
out = app(["go"], [["write_file", {"path": "C:\\Windows\\agent_test.txt", "content": "x"}]])
check("writing into the Windows folder is refused", results() and "efused" in results()[0] and not os.path.exists("C:\\Windows\\agent_test.txt"), (results(), out))
out = app(["go"], [["write_file", {"path": os.path.join(roaming, "agent", "config.json"), "content": "{}"}]])
check("the app's own settings cannot be overwritten", results() and "efused" in results()[0], (results(), out))

target = os.path.join(work, "note.txt")
out = app(["go"], [["write_file", {"path": target, "content": "hello\nworld\n"}], ["read_file", {"path": target}]])
r = results()
check("a file is written and read back", os.path.exists(target) and len(r) == 2 and "world" in r[1], (r, out))

out = app(["go"], [["run_command", {"command": "'caf" + "\u00e9 \u2713'"}]])
check("accented and symbol characters survive", results() and "caf\u00e9 \u2713" in results()[0], (results(), out))

out = app(["go"], [["run_command", {"command": "Start-Sleep 30", "background": True}]])
check("a background command is started", results() and "pid" in results()[0], (results(), out))

os.remove(target)
json.dump([["write_file", {"path": target, "content": "x"}], ["run_command", {"command": "echo hi"}]], open(env["MOCK_SCRIPT"], "w"))
out = app([], [["write_file", {"path": target, "content": "x"}], ["run_command", {"command": "echo hi"}]], stdin="/plan on\ngo\n/quit\n")
r = results()
check("plan mode refuses file changes and commands", not os.path.exists(target) and len(r) == 2 and "Plan mode is on" in r[0] and r[1].startswith("Not run"), (r, out))

out = app(["--check"], [])
check("the check command runs and names Windows", "Windows" in out, out)

out = app(["--version"], [])
check("version is shown", "agent" in out.lower(), out)

out = app([], [], stdin="/system\n/quit\n")
check("the date and time given to the AI is the local time with its offset", "(UTC+" in out or "(UTC-" in out, out[-600:])

# MCP program started through a .cmd launcher, found without its extension
launcher = os.path.join(home, "bin")
os.makedirs(launcher)
with open(os.path.join(launcher, "mcpwrap.cmd"), "w") as f:
    f.write('@"%s" "%s" %%*\r\n' % (sys.executable, os.path.join(HERE, "mock_mcp.py")))
env["PATH"] = launcher + os.pathsep + env["PATH"]
env["MCP_MARK"] = os.path.join(home, "mark.txt")
write_cfg(mcp_servers=[{"name": "demo", "command": "mcpwrap", "args": []}])
out = app(["use tools"], [["mcp__demo__echo", {"text": "hi"}]])
check("an MCP program behind a .cmd launcher starts and its tool works", results() and results()[0].startswith("echo: hi"), (results(), out))
write_cfg()

print("\n%d failure(s)" % len(failures))
sys.exit(1 if failures else 0)

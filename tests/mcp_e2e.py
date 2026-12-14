"""MCP programs: tools offered, approval, plan and confined modes, env, errors."""
import json, os, subprocess, sys, tempfile, time, glob

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BIN = os.environ.get("MERIDIAN_BIN", os.path.join(ROOT, "target", "release", "meridian"))
HERE = os.path.dirname(os.path.abspath(__file__))
PORT = 18986
failures = []


def check(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else "  " + str(detail)[:900]))
    if not cond:
        failures.append(name)


home = tempfile.mkdtemp(dir=os.path.expanduser("~"))
work = os.path.join(home, "work")
os.makedirs(work)
cfgdir = os.path.join(home, ".config", "meridian")
os.makedirs(cfgdir)
MARK = os.path.join(home, "mark.txt")
mock = os.path.join(HERE, "mock_mcp.py")
env = {k: v for k, v in os.environ.items() if k.lower() not in ("http_proxy", "https_proxy", "all_proxy")}
env.update(HOME=home, NO_COLOR="1", MOCK_SCRIPT=home + "/script.json", MCP_MARK=MARK)


def write_cfg(**kw):
    cfg = {"providers": [{"name": "mock", "kind": "openai", "base_url": f"http://127.0.0.1:{PORT}/v1", "api_key": "test-key", "model": "m", "auth": "bearer"}],
           "active": "mock", "approval": "destructive",
           "mcp_servers": [{"name": "demo", "command": sys.executable, "args": [mock], "env": {"MOCK_TOKEN": "abcd1234efgh5678"}}]}
    cfg.update(kw)
    json.dump(cfg, open(cfgdir + "/config.json", "w"))


def app(args, steps, stdin="/quit\n", expect_stdin=True):
    json.dump(steps, open(home + "/script.json", "w"))
    srv = subprocess.Popen([sys.executable, os.path.join(HERE, "mock_provider.py"), str(PORT), "script"], env=env)
    time.sleep(0.8)
    try:
        r = subprocess.run([BIN] + args, input=stdin, capture_output=True, text=True, env=env, timeout=90, cwd=work)
    finally:
        srv.terminate()
        srv.wait()
    return r.stdout + r.stderr


def app_answering(args, steps, answer):
    """Starts the app and sends `answer` only once the approval question has appeared."""
    import select
    json.dump(steps, open(home + "/script.json", "w"))
    srv = subprocess.Popen([sys.executable, os.path.join(HERE, "mock_provider.py"), str(PORT), "script"], env=env)
    time.sleep(0.8)
    p = subprocess.Popen([BIN] + args, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, env=env, cwd=work)
    seen = ""
    end = time.time() + 60
    sent = False
    while time.time() < end and p.poll() is None:
        r, _, _ = select.select([p.stdout], [], [], 0.2)
        if r:
            ch = os.read(p.stdout.fileno(), 4096).decode("utf-8", "replace")
            seen += ch
            if "allow?" in seen and not sent:
                p.stdin.write(answer + "\n")
                p.stdin.flush()
                sent = True
            if sent and "finished" in seen:
                p.stdin.write("/quit\n")
                p.stdin.flush()
                break
    try:
        p.wait(timeout=20)
    except subprocess.TimeoutExpired:
        p.kill()
    srv.terminate(); srv.wait()
    return seen


def results():
    fs = glob.glob(home + "/.local/share/meridian/sessions/*/session.json")
    s = json.load(open(max(fs, key=os.path.getmtime)))
    return [p["content"] for m in s["messages"] for p in m["parts"] if p["type"] == "tool_result"]


write_cfg()
out = app(["use tools"], [["mcp__demo__echo", {"text": "hi"}]])
r = results()
check("read-only tool runs without asking and its result comes back", r and r[0].startswith("echo: hi"), (r, out))
check("the program's environment is passed, and secret-looking values are hidden", "abcd1234efgh5678" not in r[0] and "hidden" in r[0], r)

try:
    os.remove(MARK)
except OSError:
    pass
out = app_answering(["delete it"], [["mcp__demo__delete_thing", {"what": "x"}]], "n")
check("a tool not marked read-only asks first, and no declines it", not os.path.exists(MARK) and results()[0] == "The user declined.", (results(), out))
out = app_answering(["delete it"], [["mcp__demo__delete_thing", {"what": "x"}]], "y")
check("yes lets it run", os.path.exists(MARK) and "deleted x" in results()[0], (results(), out))

os.remove(MARK)
write_cfg(approval="auto")
out = app(["delete it"], [["mcp__demo__delete_thing", {"what": "auto"}]])
check("auto mode runs it without asking", os.path.exists(MARK), (results(), out))

os.remove(MARK)
out = app(["fail"], [["mcp__demo__fail", {}]])
check("a tool error is passed to the agent as an error", results()[0] == "it broke", results())

out = app(["x"], [["mcp__demo__nothing", {}]])
check("an unknown tool name is rejected", "not an available tool" in results()[0], results())

# plan mode: needs the REPL switch
json.dump([["mcp__demo__delete_thing", {"what": "plan"}], ["mcp__demo__echo", {"text": "plan"}]], open(home + "/script.json", "w"))
srv = subprocess.Popen([sys.executable, os.path.join(HERE, "mock_provider.py"), str(PORT), "script"], env=env)
time.sleep(0.8)
subprocess.run([BIN], input="/plan on\ngo\n/quit\n", capture_output=True, text=True, env=env, timeout=90, cwd=work)
srv.terminate(); srv.wait()
r = results()
check("plan mode refuses a tool that is not read-only and allows one that is", not os.path.exists(MARK) and "Plan mode is on" in r[0] and r[1].startswith("echo: plan"), r)

# confined
os.makedirs(home + "/box", exist_ok=True)
write_cfg(approval="auto", confine=home + "/box")
out = app(["x"], [["mcp__demo__echo", {"text": "c"}]])
check("confined mode refuses MCP tools", "confined mode is on" in results()[0], results())
write_cfg()

# bad program
write_cfg(mcp_servers=[{"name": "broken", "command": "/nonexistent/program", "args": []}])
out = app(["x"], [])
check("a program that cannot start is explained, not fatal", "could not be used" in out and "could not start" in out, out)

# commands
write_cfg(mcp_servers=[])
out = app([], [], stdin=f"/mcp add demo {sys.executable} {mock}\n/mcp env demo MOCK_TOKEN=zzz\n/mcp remove demo\n/mcp\n/quit\n")
check("/mcp add starts the program and lists its tools", "demo: ready, 3 tool(s)" in out, out)
check("/mcp remove and an empty list", "No MCP programs" in out, out)
cfg = json.load(open(cfgdir + "/config.json"))
check("removed program is gone from settings", cfg["mcp_servers"] == [], cfg["mcp_servers"])

# export keeps env names, drops values; --check
write_cfg()
out = subprocess.run([BIN, "--check"], capture_output=True, text=True, env=env, cwd=work)
check("--check reports the program", "demo started and offers 3 tool(s)" in out.stdout or "demo started" in out.stdout, out.stdout)

print("\n%d failed" % len(failures) if failures else "\nall passed")
sys.exit(1 if failures else 0)

"""A background command can still be stopped after the app restarts, and a reused pid is never stopped."""
import glob, json, os, re, subprocess, sys, tempfile, time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BIN = os.environ.get("AGENT_BIN", os.path.join(ROOT, "target", "release", "agent"))
HERE = os.path.dirname(os.path.abspath(__file__))
PORT = 18995
failures = []


def check(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else "  " + str(detail)[:900]))
    if not cond:
        failures.append(name)


home = tempfile.mkdtemp(dir=os.path.expanduser("~"))
work = os.path.join(home, "work")
os.makedirs(work)
cfgdir = os.path.join(home, ".config", "agent")
os.makedirs(cfgdir)
json.dump({"providers": [{"name": "mock", "kind": "openai", "base_url": f"http://127.0.0.1:{PORT}/v1", "api_key": "test-key", "model": "m", "auth": "bearer"}],
           "active": "mock", "approval": "auto"}, open(cfgdir + "/config.json", "w"))
script = os.path.join(home, "script.json")
env = {k: v for k, v in os.environ.items() if k.lower() not in ("http_proxy", "https_proxy", "all_proxy")}
env.update(HOME=home, NO_COLOR="1", MOCK_SCRIPT=script)
MARK = "sleep 4321"


def run(steps):
    json.dump(steps, open(script, "w"))
    srv = subprocess.Popen([sys.executable, os.path.join(HERE, "mock_provider.py"), str(PORT), "script"], env=env)
    time.sleep(0.8)
    try:
        out = subprocess.run([BIN, "go"], input="/quit\n", capture_output=True, text=True, env=env, cwd=work, timeout=60)
    finally:
        srv.terminate()
    sessions = sorted(glob.glob(home + "/.local/share/agent/sessions/*/session.json"), key=os.path.getmtime)
    s = json.load(open(sessions[-1]))
    return [p["content"] for m in s["messages"] for p in m["parts"] if p["type"] == "tool_result"], os.path.dirname(sessions[-1])


def alive():
    return subprocess.run(["pgrep", "-f", "^" + MARK + "$"], capture_output=True).returncode == 0


def adopt(record, pid):
    """Steps that put an earlier record into the session of the run that is going on, then stop the pid."""
    keep = os.path.join(home, "record.txt")
    open(keep, "w").write(record)
    here = "cp %s \"$(ls -dt %s/.local/share/agent/sessions/*/ | head -1)background.txt\"" % (keep, home)
    return [("run_command", {"command": here}), ("stop_process", {"pid": pid})]


res, sdir = run([("run_command", {"command": MARK, "background": True})])
pid = int(re.search(r"pid (\d+)", res[0]).group(1))
check("the background command started", alive(), res)
record = open(sdir + "/background.txt").read()
check("it was written down with its start time", re.match(r"%d \d+\n" % pid, record), record)

res, _ = run([("stop_process", {"pid": pid})])
check("a pid nobody wrote down is not stopped", "was not started by this app" in res[0] and alive(), res)

res, _ = run(adopt(record, pid))
time.sleep(1)
check("after a restart it is found and stopped", "Sent stop signals" in res[1], res)
check("and it is really gone", not alive())

res, _ = run([("run_command", {"command": MARK, "background": True})])
pid2 = int(re.search(r"pid (\d+)", res[0]).group(1))
wrong = "%d %d\n" % (pid2, 1)
res, _ = run(adopt(wrong, pid2))
check("a pid that now belongs to another program is not stopped", "different program" in res[1] and alive(), res)
subprocess.run(["pkill", "-f", "^" + MARK + "$"])

print("\n%d failure(s)" % len(failures))
sys.exit(1 if failures else 0)

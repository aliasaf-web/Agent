"""Backup service, task list and --check (terminal)."""
import json, os, subprocess, sys, tempfile, time, glob

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BIN = os.environ.get("MERIDIAN_BIN", os.path.join(ROOT, "target", "release", "meridian"))
HERE = os.path.dirname(os.path.abspath(__file__))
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
env = {k: v for k, v in os.environ.items() if k.lower() not in ("http_proxy", "https_proxy", "all_proxy")}
env.update(HOME=home, NO_COLOR="1")


def prov(name, port, key):
    return {"name": name, "kind": "openai", "base_url": f"http://127.0.0.1:{port}/v1", "api_key": key, "model": "m", "auth": "bearer"}


def write_cfg(**kw):
    cfg = {"providers": [prov("main", 18981, "wrong-key"), prov("backup", 18982, "test-key")], "active": "main", "approval": "auto"}
    cfg.update(kw)
    json.dump(cfg, open(os.path.join(cfgdir, "config.json"), "w"))


def servers(script=None, mode=None):
    sf = os.path.join(home, "script.json")
    procs = []
    json.dump(script or [], open(sf, "w"))
    e1 = dict(env, MOCK_SCRIPT=sf)
    procs.append(subprocess.Popen([sys.executable, os.path.join(HERE, "mock_provider.py"), "18981"], env=e1))
    args = [sys.executable, os.path.join(HERE, "mock_provider.py"), "18982"] + ([mode] if mode else [])
    procs.append(subprocess.Popen(args, env=e1))
    time.sleep(1.0)
    return procs


def stop(procs):
    for p in procs:
        p.terminate()
        p.wait()


def app(args, stdin="/quit\n", **kw):
    procs = servers(**kw)
    try:
        r = subprocess.run([BIN] + args, input=stdin, capture_output=True, text=True, env=env, timeout=120, cwd=work)
    finally:
        stop(procs)
    return r.stdout + r.stderr, r.returncode


def newest():
    fs = glob.glob(os.path.join(home, ".local", "share", "meridian", "sessions", "*", "session.json"))
    return sorted((json.load(open(f)) for f in fs), key=lambda s: s["updated"], reverse=True)[0]


# ---- backup service
write_cfg(fallback="backup")
out, _ = app(["do the thing"])
s = newest()
last = [m for m in s["messages"] if m["role"] == "assistant"][-1]["parts"][-1].get("text", "")
check("backup: main rejects the key, backup finishes the task", "Finished" in last and s["status"] == "finished", (out, s["status"]))
check("backup: the switch is announced", 'Switching to your backup service "backup"' in out, out)

write_cfg()
out, _ = app(["do the thing"])
check("backup: not chosen means no switch, the task pauses", newest()["status"] == "paused" and "Switching" not in out, out)

write_cfg(fallback="backup", providers=[prov("main", 18981, "wrong-key"), prov("backup", 18982, "also-wrong")])
out, _ = app(["do the thing"])
s = newest()
check("backup: when both fail the task pauses with an explanation", s["status"] == "paused" and "rejected" in out.lower(), (out, s["status"]))

write_cfg(providers=[prov("main", 18981, "wrong-key")])
out, _ = app(["do the thing"])
check("backup: with no backup the task pauses as before", newest()["status"] == "paused" and "Switching" not in out, out)

write_cfg(providers=[prov("main", 18981, "test-key"), prov("backup", 18982, "test-key")])
out, _ = app([], stdin="n\n/fallback backup\n/fallback\n/fallback main\n/fallback nothing\n/fallback off\n/quit\n")
check("backup: /fallback sets, shows and rejects bad names", "Backup service: backup" in out and "already your main" in out and "No provider named nothing" in out and "No backup service" in out, out)

# ---- task list
write_cfg(providers=[prov("main", 18981, "test-key")])
steps = [
    ["update_tasks", {"tasks": [{"text": "Read the file", "status": "doing"}, {"text": "Write the summary", "status": "pending"}]}],
    ["update_tasks", {"tasks": [{"text": "Read the file", "status": "done"}, {"text": "Write the summary", "status": "doing"}]}],
    ["update_tasks", {"tasks": [{"text": "Bad", "status": "sleeping"}]}],
]
srv = None
procs = servers(script=steps, mode=None)
stop(procs)
# the main mock above is not in script mode; run script mode on 18981 explicitly
sf = os.path.join(home, "script.json")
json.dump(steps, open(sf, "w"))
p = subprocess.Popen([sys.executable, os.path.join(HERE, "mock_provider.py"), "18981", "script"], env=dict(env, MOCK_SCRIPT=sf))
time.sleep(1)
try:
    r = subprocess.run([BIN, "plan my work"], input="/quit\n", capture_output=True, text=True, env=env, timeout=90, cwd=work)
finally:
    p.terminate()
    p.wait()
out = r.stdout + r.stderr
s = newest()
res = [x["content"] for m in s["messages"] for x in m["parts"] if x["type"] == "tool_result"]
check("tasks: list is shown with progress marks", "[>] Read the file" in out and "[x] Read the file" in out and "[>] Write the summary" in out, out)
check("tasks: tool reports how many are done", "1 of 2 done" in res[1], res)
check("tasks: the latest valid list is saved in the session", [t["status"] for t in s["tasks"]] == ["done", "doing"], s["tasks"])
check("tasks: an invalid status is refused without losing the list", "pending, doing or done" in res[2], res)

# ---- --check
write_cfg(providers=[prov("main", 18981, "test-key")])
procs = servers()
r = subprocess.run([BIN, "--check"], capture_output=True, text=True, env=env, timeout=60, cwd=work)
stop(procs)
out = r.stdout
check("check: healthy setup reports no problems and exits 0", "No problems found" in out and r.returncode == 0 and "key was accepted" in out, out)
check("check: reports safety features and folders", "Plan mode and folder confinement" in out and "Can write to the settings folder" in out, out)

write_cfg()
procs = servers()
r = subprocess.run([BIN, "--check"], capture_output=True, text=True, env=env, timeout=60, cwd=work)
stop(procs)
out = r.stdout
check("check: bad key is called out with a fix and exits 1", "PROBLEM" in out and "rejected the API key" in out and r.returncode == 1, out)

write_cfg(fallback="backup")
r = subprocess.run([BIN, "--check"], capture_output=True, text=True, env=env, timeout=60, cwd=work)
check("check: unreachable service is a problem, not a crash", "PROBLEM" in r.stdout and r.returncode == 1 and "Traceback" not in r.stderr, r.stdout + r.stderr)

json.dump({"providers": [], "active": ""}, open(os.path.join(cfgdir, "config.json"), "w"))
r = subprocess.run([BIN, "--check"], capture_output=True, text=True, env=env, timeout=60, cwd=work)
check("check: no service set up is explained", "No service is set up yet" in r.stdout, r.stdout)

print("\n%d failed" % len(failures) if failures else "\nall passed")
sys.exit(1 if failures else 0)

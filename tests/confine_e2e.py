"""Plan mode and confined mode, end to end. Run as a normal user. Needs a kernel with Landlock for the command checks."""
import json, os, subprocess, sys, tempfile, time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BIN = os.environ.get("MERIDIAN_BIN", os.path.join(ROOT, "target", "release", "meridian"))
HERE = os.path.dirname(os.path.abspath(__file__))
failures = []


def check(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else "  " + str(detail)[:600]))
    if not cond:
        failures.append(name)


def run(steps, confine="", plan=False, port=18970, home=None, repl=""):
    home = home or tempfile.mkdtemp(dir=os.path.expanduser('~'))
    cfgdir = os.path.join(home, ".config", "meridian")
    os.makedirs(cfgdir, exist_ok=True)
    cfg = {"providers": [{"name": "mock", "kind": "openai", "base_url": f"http://127.0.0.1:{port}/v1", "api_key": "test-key", "model": "m", "auth": "bearer"}],
           "active": "mock", "approval": "auto", "confine": confine}
    json.dump(cfg, open(os.path.join(cfgdir, "config.json"), "w"))
    sf = os.path.join(home, "script.json")
    json.dump(steps, open(sf, "w"))
    srv = subprocess.Popen([sys.executable, os.path.join(HERE, "mock_provider.py"), str(port), "script"], env=dict(os.environ, MOCK_SCRIPT=sf))
    time.sleep(0.8)
    env = dict(os.environ, HOME=home, NO_COLOR="1", NO_PROXY="127.0.0.1", no_proxy="127.0.0.1")
    for k in list(env):
        if k.lower() in ("http_proxy", "https_proxy", "all_proxy"):
            env.pop(k)
    env.pop("XDG_CONFIG_HOME", None); env.pop("XDG_DATA_HOME", None)
    work = os.path.join(home, "work")
    os.makedirs(work, exist_ok=True)
    try:
        stdin = ("/plan on\n" if plan else "") + repl + "/quit\n"
        # the first message is given as an argument; plan is switched on by a REPL command, so start with a REPL message instead
        if plan:
            out = subprocess.run([BIN], input="/plan on\ngo\n/quit\n", capture_output=True, text=True, env=env, timeout=90, cwd=work)
        else:
            out = subprocess.run([BIN, "go"], input="/quit\n", capture_output=True, text=True, env=env, timeout=90, cwd=work)
    finally:
        srv.terminate()
    sess_root = os.path.join(home, ".local", "share", "meridian", "sessions")
    results = []
    for sid in os.listdir(sess_root) if os.path.isdir(sess_root) else []:
        s = json.load(open(os.path.join(sess_root, sid, "session.json")))
        for m in s["messages"]:
            for part in m.get("parts", []):
                if part.get("type") == "tool_result":
                    results.append(part["content"])
    return out, results, home, work


def texts(results):
    return [str(r) for r in results]


# ---- confined mode
tmp = tempfile.mkdtemp(dir=os.path.expanduser('~'))
home = tempfile.mkdtemp(dir=os.path.expanduser('~'))
box = os.path.join(home, "box")
os.makedirs(box)
secret = os.path.join(home, "secret.txt")
open(secret, "w").write("TOPSECRET")
steps = [
    ["write_file", {"path": box + "/in.txt", "content": "ok"}],
    ["write_file", {"path": home + "/outside.txt", "content": "no"}],
    ["read_file", {"path": secret}],
    ["run_command", {"command": f"echo hi > {box}/cmd_in.txt && echo done-inside"}],
    ["run_command", {"command": f"echo hi > {home}/cmd_out.txt; echo status=$?"}],
    ["run_command", {"command": f"cat {secret}; echo status=$?"}],
    ["run_command", {"command": f"cat {home}/.config/meridian/config.json; echo status=$?"}],
    ["run_command", {"command": "ls /usr/bin | head -1; echo sys-read-ok"}],
    ["run_command", {"command": f"ln -s {home} {box}/link; echo hi > {box}/link/via_symlink.txt; echo status=$?"}],
    ["run_command", {"command": "echo x > /tmp/meridian_confine_ok && echo tmp-ok"}],
]
out, res, home, work = run(steps, confine=box, home=home, port=18971)
t = texts(res)
check("confined: write inside works", os.path.exists(box + "/in.txt"))
check("confined: file tool write outside refused", not os.path.exists(home + "/outside.txt") and "confined mode" in t[1], t[1:2])
check("confined: file tool read outside refused", "TOPSECRET" not in "".join(t) and "confined mode" in t[2], t[2:3])
check("confined: command write inside works", os.path.exists(box + "/cmd_in.txt") and "done-inside" in t[3], t[3:4])
check("confined: command write outside blocked by kernel", not os.path.exists(home + "/cmd_out.txt") and "status=0" not in t[4], t[4:5])
check("confined: command cannot read outside", "TOPSECRET" not in "".join(t) and "status=0" not in t[5], t[5:6])
check("confined: command cannot read the app's keys", "test-key" not in "".join(t) and "status=0" not in t[6], t[6:7])
check("confined: system programs still run", "sys-read-ok" in t[7], t[7:8])
check("confined: symlink escape blocked", not os.path.exists(home + "/via_symlink.txt") and "status=0" not in t[8], t[8:9])
check("confined: /tmp usable", "tmp-ok" in t[9], t[9:10])

# ---- plan mode
home2 = tempfile.mkdtemp(dir=os.path.expanduser('~'))
steps = [
    ["write_file", {"path": home2 + "/work/p.txt", "content": "no"}],
    ["memory_save", {"text": "plan memory"}],
    ["run_command", {"command": f"echo hi > {home2}/work/q.txt; echo status=$?"}],
    ["run_command", {"command": "ls / | head -2; echo read-ok"}],
]
out, res, home2, work2 = run(steps, plan=True, home=home2, port=18972)
t = texts(res)
check("plan: write_file refused", not os.path.exists(work2 + "/p.txt") and "Plan mode is on" in t[0], t[:1])
check("plan: memory change refused", "Plan mode is on" in t[1], t[1:2])
check("plan: command write blocked by kernel", not os.path.exists(work2 + "/q.txt") and "status=0" not in t[2], t[2:3])
check("plan: read-only command works", "read-ok" in t[3], t[3:4])

print("\n%d failed" % len(failures) if failures else "\nall passed")
sys.exit(1 if failures else 0)

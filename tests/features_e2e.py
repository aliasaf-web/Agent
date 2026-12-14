"""Secret hiding, session rename/duplicate/search/retry/edit, settings export/import/reset (terminal)."""
import json, os, subprocess, sys, tempfile, time, glob

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BIN = os.environ.get("MERIDIAN_BIN", os.path.join(ROOT, "target", "release", "meridian"))
HERE = os.path.dirname(os.path.abspath(__file__))
failures = []
PORT = 18990


def check(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else "  " + str(detail)[:700]))
    if not cond:
        failures.append(name)


home = tempfile.mkdtemp(dir=os.path.expanduser("~"))
work = os.path.join(home, "work")
os.makedirs(work)
cfgdir = os.path.join(home, ".config", "meridian")
os.makedirs(cfgdir)
APPKEY = "test-key-APP-0123456789"
json.dump({"providers": [{"name": "mock", "kind": "openai", "base_url": f"http://127.0.0.1:{PORT}/v1", "api_key": APPKEY, "model": "m", "auth": "bearer"}],
           "active": "mock", "approval": "auto"}, open(os.path.join(cfgdir, "config.json"), "w"))
env = {k: v for k, v in os.environ.items() if k.lower() not in ("http_proxy", "https_proxy", "all_proxy")}
env.update(HOME=home, NO_COLOR="1")
script = os.path.join(home, "script.json")


def app(args, stdin="/quit\n", steps=None):
    json.dump(steps or [], open(script, "w"))
    srv = subprocess.Popen([sys.executable, os.path.join(HERE, "mock_provider.py"), str(PORT), "script"], env=dict(env, MOCK_SCRIPT=script))
    time.sleep(0.8)
    try:
        r = subprocess.run([BIN] + args, input=stdin, capture_output=True, text=True, env=env, timeout=90, cwd=work)
    finally:
        srv.terminate()
        srv.wait()
    return r.stdout + r.stderr


def sessions():
    out = []
    for f in glob.glob(os.path.join(home, ".local", "share", "meridian", "sessions", "*", "session.json")):
        out.append(json.load(open(f)))
    return sorted(out, key=lambda s: s["updated"], reverse=True)


def results(s):
    return [p["content"] for m in s["messages"] for p in m["parts"] if p["type"] == "tool_result"]


# ---- secret hiding
envfile = os.path.join(work, "app.env")
open(envfile, "w").write("DB_PASSWORD=hunter2hunter2\nNAME=public-value\nGEMINI=AIzaSyA1234567890abcdefghijklmnopqrstuv\n")
steps = [
    ["read_file", {"path": envfile}],
    ["run_command", {"command": f"cat {envfile}; echo {APPKEY}"}],
    ["write_file", {"path": work + "/bad.txt", "content": "password=[hidden:value]"}],
]
app(["read my env"], steps=steps)
s = sessions()[0]
r = "\n".join(results(s))
check("secrets: values hidden in read_file and command output", "hunter2hunter2" not in r and "AIzaSyA1234" not in r, r)
check("secrets: ordinary values kept", "public-value" in r)
check("secrets: the app's own key is hidden", APPKEY not in r and "[hidden:app-key]" in r, r)
check("secrets: nothing secret saved in the session file", "hunter2hunter2" not in json.dumps(s))
check("secrets: writing a hidden marker is refused", not os.path.exists(work + "/bad.txt") and "[hidden:" in results(s)[2] and "Not run" in results(s)[2], results(s)[2:])

out = app([], stdin="/set secrets off\n/quit\n")
cfg = json.load(open(os.path.join(cfgdir, "config.json")))
check("secrets: can be turned off", cfg.get("mask_secrets") is False, cfg)
app(["read my env again"], steps=steps[:1])
r = "\n".join(results(sessions()[0]))
check("secrets off: values are visible but the app key still hidden", "hunter2hunter2" in r, r)
app([], stdin="/set secrets on\n/quit\n")

def num_of(title, exclude="Copy of"):
    out = app([], stdin="/sessions\n/quit\n")
    for l in out.splitlines():
        if title in l and exclude not in l:
            import re
            return re.search(r'(\d+)\s+\d{4}-|(\d+)\s+\S+\s+\[', l).group(0).split()[0]
    raise SystemExit("no session titled " + title)


# ---- sessions
app(["Please total the quarterly INVOICES for me"])
app(["Second topic about gardening"])
out = app([], stdin="/search invoices\n/search zzzznothing\n/quit\n")
check("search: finds a session by what was said, ignoring case", "INVOICES" in out and "Please total" in out, out)
check("search: says so when nothing matches", 'No session mentions "zzzznothing"' in out, out)

out = app([], stdin="/sessions\n/quit\n")
lines = [l for l in out.splitlines() if "invoices" in l.lower()]
num = lines[0].split()[0] if lines else "2"
before = len(sessions())
out = app([], stdin=f"/duplicate {num}\n/quit\n")
check("duplicate: makes a new session with the same conversation", len(sessions()) == before + 1 and any(x["title"].startswith("Copy of Please total") for x in sessions()), out)
dup = [x for x in sessions() if x["title"].startswith("Copy of")][0]
orig = [x for x in sessions() if x["title"].startswith("Please total")][0]
check("duplicate: copy has its own id and same messages", dup["id"] != orig["id"] and len(dup["messages"]) == len(orig["messages"]))

num = num_of("Please total the quarterly INVOICES")
out = app([], stdin=f"/resume {num}\n/rename Quarterly totals\n/quit\n")
check("rename: title changes and is saved", any(x["title"] == "Quarterly totals" for x in sessions()), out)
check("rename: only that session changed", any(x["title"].startswith("Second topic") for x in sessions()))

# ---- retry / edit
qnum = num_of("Quarterly totals")
out = app([], stdin=f"/resume {qnum}\n/history\n/retry\ny\n/quit\n")
s = [x for x in sessions() if x["title"] == "Quarterly totals"][0]
turns = [m for m in s["messages"] if m["role"] == "user"]
check("history: lists what was sent", "Please total the quarterly" in out, out)
check("retry: the message is sent again, not duplicated", len(turns) == 1 and len(s["messages"]) == 2, [m["role"] for m in s["messages"]])
qnum = num_of("Quarterly totals")
out = app([], stdin=f"/resume {qnum}\n/edit 1 Please total the MONTHLY figures\ny\n/quit\n")
s = [x for x in sessions() if x["id"] == s["id"]][0]
texts = [m["parts"][0].get("text") for m in s["messages"] if m["role"] == "user"]
check("edit: the message is replaced and everything after it is gone", texts == ["Please total the MONTHLY figures"] and len(s["messages"]) == 2, (texts, out))
qnum = num_of("Quarterly totals")
out = app([], stdin=f"/resume {qnum}\n/edit 1 nope\nn\n/quit\n")
s2 = [x for x in sessions() if x["id"] == s["id"]][0]
check("edit: answering no changes nothing", s2["messages"][0]["parts"][0]["text"] == "Please total the MONTHLY figures", out)
qnum = num_of("Quarterly totals")
out = app([], stdin=f"/resume {qnum}\n/retry 9\n/quit\n")
check("retry: an unknown number is explained", "Give the number from /history" in out, out)

# ---- settings export / import / reset
exp = os.path.join(work, "settings.json")
cfg = json.load(open(os.path.join(cfgdir, "config.json")))
cfg["instructions"] = "answer briefly"
json.dump(cfg, open(os.path.join(cfgdir, "config.json"), "w"))
out = app([], stdin=f"/export {exp}\n/quit\n")
exported = open(exp).read() if os.path.exists(exp) else ""
check("export: file written without keys", "answer briefly" in exported and APPKEY not in exported, out)
check("export: file is private", os.path.exists(exp) and (os.stat(exp).st_mode & 0o077) == 0)
out = app([], stdin="/reset\ny\n/quit\n")
cfg = json.load(open(os.path.join(cfgdir, "config.json")))
check("reset: settings back to defaults, sessions kept", cfg["providers"] == [] and cfg.get("instructions", "") == "" and len(sessions()) >= 3, cfg)
out = app(["--import", exp])
cfg = json.load(open(os.path.join(cfgdir, "config.json")))
check("import: settings restored, missing key is called out", cfg["instructions"] == "answer briefly" and "need an API key" in out and cfg["providers"][0]["api_key"] == "", (out, cfg))
bad = os.path.join(work, "bad.json")
open(bad, "w").write('{"providers": []}')
out = app(["--import", bad])
check("import: a file from somewhere else is refused", "not exported from Meridian" in out, out)

print("\n%d failed" % len(failures) if failures else "\nall passed")
sys.exit(1 if failures else 0)

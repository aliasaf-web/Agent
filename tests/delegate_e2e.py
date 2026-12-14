"""Helper agents: report returned, helper work stays out of the main conversation, tools, plan mode, undo, cleanup."""
import json, os, shutil, subprocess, sys, tempfile, time, glob

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BIN = os.environ.get("MERIDIAN_BIN", os.path.join(ROOT, "target", "release", "meridian"))
HERE = os.path.dirname(os.path.abspath(__file__))
PORT = 18987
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
LOG = home + "/requests.log"
env = {k: v for k, v in os.environ.items() if k.lower() not in ("http_proxy", "https_proxy", "all_proxy")}
env.update(HOME=home, NO_COLOR="1", MOCK_SCRIPT=home + "/script.json", MOCK_LOG=LOG)
TARGET = work + "/helper.txt"


def write_cfg(**kw):
    cfg = {"providers": [{"name": "mock", "kind": "openai", "base_url": f"http://127.0.0.1:{PORT}/v1", "api_key": "test-key", "model": "m", "auth": "bearer"}],
           "active": "mock", "approval": "auto"}
    cfg.update(kw)
    json.dump(cfg, open(cfgdir + "/config.json", "w"))


def run(helper_first, stdin="go\n/quit\n"):
    json.dump({"task": "write the file and report", "helper_first": helper_first}, open(home + "/script.json", "w"))
    if os.path.exists(LOG):
        os.remove(LOG)
    srv = subprocess.Popen([sys.executable, os.path.join(HERE, "mock_provider.py"), str(PORT), "delegate"], env=env)
    time.sleep(0.8)
    try:
        r = subprocess.run([BIN], input=stdin, capture_output=True, text=True, env=env, timeout=90, cwd=work)
    finally:
        srv.terminate()
        srv.wait()
    return r.stdout + r.stderr


def sessions():
    return [json.load(open(f)) for f in glob.glob(home + "/.local/share/meridian/sessions/*/session.json")]


def texts(s):
    return [p.get("text", "") for m in s["messages"] for p in m["parts"] if p["type"] == "text"]


write_cfg()
out = run(["write_file", {"path": TARGET, "content": "from helper\n"}])
ss = sessions()
check("only the main session is kept; the helper's own session is removed", len(ss) == 1, [s["title"] for s in ss])
main = ss[0]
final = " ".join(texts(main))
check("the main agent receives the helper's report", "PARENT-GOT" in final and "HELPER-REPORT" in final, final)
check("the helper really did the work", open(TARGET).read() == "from helper\n" if os.path.exists(TARGET) else False)
uses = [p["name"] for m in main["messages"] for p in m["parts"] if p["type"] == "tool_use"]
check("the helper's own tool calls stay out of the main conversation", uses == ["delegate"], uses)
check("progress is shown", "helper started" in out and "helper finished" in out, out)
check("the helper had no delegate or task-list tool", "HELPER-SAW-FORBIDDEN-TOOLS" not in final and "HELPER-SAW-FORBIDDEN-TOOLS" not in out, final)
check("helper tokens are counted in the session", main["tokens_in"] >= 15, main["tokens_in"])

shutil.rmtree(home + "/.local/share/meridian/sessions")
run(["write_file", {"path": TARGET, "content": "again\n"}])
check("the helper's later write replaced the file", open(TARGET).read() == "again\n")
out = run(["write_file", {"path": TARGET, "content": "x"}], stdin="/resume 1\n/undo\n/quit\n")
check("a file changed by a helper can be undone", "Restored" in out, out)
check("after undo the earlier content is back", open(TARGET).read() == "from helper\n", open(TARGET).read())

os.remove(TARGET)
write_cfg(approval="auto")
out = run(["write_file", {"path": TARGET, "content": "plan\n"}], stdin="/plan on\ngo\n/quit\n")
check("plan mode applies to the helper too", not os.path.exists(TARGET) and "Plan mode is on" in out + json.dumps(sessions()), out)

os.makedirs(home + "/box", exist_ok=True)
write_cfg(confine=home + "/box")
out = run(["write_file", {"path": TARGET, "content": "escape\n"}])
check("confined mode applies to the helper too", not os.path.exists(TARGET), out)

print("\n%d failure(s)" % len(failures))
sys.exit(1 if failures else 0)

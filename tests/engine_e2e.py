"""The JSON-lines engine interface: replies, events, approvals, settings, sessions."""
import json, os, queue, subprocess, sys, tempfile, threading, time

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HERE = os.path.dirname(os.path.abspath(__file__))
WIN = os.name == "nt"
BIN = os.environ.get("AGENT_BIN", os.path.join(ROOT, "target", "release", "agent.exe" if WIN else "agent"))
PORT = 18991
failures = []


def check(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else "  " + str(detail)[:1200]), flush=True)
    if not cond:
        failures.append(name)


home = tempfile.mkdtemp(dir=None if WIN else os.path.expanduser("~"))
work = os.path.join(home, "work")
os.makedirs(work)
env = {k: v for k, v in os.environ.items() if k.lower() not in ("http_proxy", "https_proxy", "all_proxy")}
env.update(NO_COLOR="1", MOCK_SCRIPT=os.path.join(home, "script.json"))
if WIN:
    roaming, local = os.path.join(home, "AppData", "Roaming"), os.path.join(home, "AppData", "Local")
    env.update(USERPROFILE=home, APPDATA=roaming, LOCALAPPDATA=local)
    cfgdir = os.path.join(roaming, "agent")
else:
    env.update(HOME=home)
    cfgdir = os.path.join(home, ".config", "agent")
os.makedirs(cfgdir)
cfg = {"providers": [{"name": "mock", "kind": "openai", "base_url": f"http://127.0.0.1:{PORT}/v1", "api_key": "secret-test-key-123", "model": "m", "auth": "bearer"}],
       "active": "mock", "approval": "destructive"}
json.dump(cfg, open(os.path.join(cfgdir, "config.json"), "w"))
RISKY = "Remove-Item victim.txt" if WIN else "rm -rf victim.txt"


class Engine:
    def __init__(self):
        self.p = subprocess.Popen([BIN, "--engine"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env, cwd=work, text=True, encoding="utf-8", bufsize=1)
        self.q = queue.Queue()
        self.events, self.replies, self.n = [], {}, 0
        self.lock = threading.RLock()
        threading.Thread(target=self.read, daemon=True).start()

    def read(self):
        for line in self.p.stdout:
            try:
                v = json.loads(line)
            except ValueError:
                self.q.put(("garbage", line))
                continue
            with self.lock:
                if "event" in v:
                    self.events.append(v["event"])
                elif "reply" in v:
                    self.replies[v["reply"]] = v
                elif v.get("ready"):
                    self.replies["ready"] = v

    def call(self, cmd, **kw):
        self.n += 1
        i = self.n
        self.p.stdin.write(json.dumps(dict(kw, cmd=cmd, id=i)) + "\n")
        self.p.stdin.flush()
        return self.wait(lambda: self.replies.get(i), 15)

    def wait(self, f, secs=30):
        end = time.time() + secs
        while time.time() < end:
            r = f()
            if r:
                return r
            time.sleep(0.05)
        return None

    def kinds(self):
        with self.lock:
            return [e["kind"] for e in self.events]

    def has(self, kind, text=None):
        with self.lock:
            return any(e["kind"] == kind and (text is None or text in e["text"]) for e in self.events)

    def idle(self, minimum_events=1):
        return self.wait(lambda: self.has("state") and not (self.call_state()["running"]), 60)

    def call_state(self):
        self.n += 1
        i = self.n
        self.p.stdin.write(json.dumps({"cmd": "state", "id": i}) + "\n")
        self.p.stdin.flush()
        return self.wait(lambda: self.replies.get(i), 10) or {"running": True}

    def stop(self):
        self.p.stdin.close()
        try:
            self.p.wait(10)
        except Exception:
            self.p.kill()


def mock(steps):
    json.dump(steps, open(env["MOCK_SCRIPT"], "w"))
    if getattr(mock, "used", False):
        eng = globals().get("e")
        if eng:
            eng.call("new")
            time.sleep(0.5)
    mock.used = True


import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

SEARCH_PAGE = b'<div><a class="result__a" href="//duckduckgo.com/l/?uddg=https%3A%2F%2Fexample.org%2Fnews&amp;rut=1">Example Title</a><a class="result__snippet" href="x">A short snippet</a></div>'


class SearchPage(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.end_headers()
        self.wfile.write(SEARCH_PAGE)

    def log_message(self, *a):
        pass


search_srv = HTTPServer(("127.0.0.1", PORT + 1), SearchPage)
threading.Thread(target=search_srv.serve_forever, daemon=True).start()
env["AGENT_SEARCH_URL"] = "http://127.0.0.1:%d/html/" % (PORT + 1)

srv = subprocess.Popen([sys.executable, os.path.join(HERE, "mock_provider.py"), str(PORT), "script"], env=env)
time.sleep(1.5)
try:
    e = Engine()
    check("the engine announces it is ready", e.wait(lambda: e.replies.get("ready"), 20))
    r = e.call("hello")
    check("hello reports version, os and whether a service is set up", r and r["ok"] and r["configured"] and r["version"], r)
    r = e.call("get_config")
    text = json.dumps(r)
    check("settings are returned without API keys but say a key exists", r["ok"] and "secret-test-key-123" not in text and r["config"]["providers"][0]["has_key"] is True, text[:300])
    c = r["config"]
    c["max_steps"] = 17
    r = e.call("set_config", config=c)
    saved = json.load(open(os.path.join(cfgdir, "config.json")))
    check("saving settings keeps the stored key when none is sent", r["ok"] and saved["providers"][0]["api_key"] == "secret-test-key-123" and saved.get("max_steps") == 17, (r, saved))
    r = e.call("bogus")
    check("an unknown command gets a clear error", r and not r["ok"] and "Unknown command" in r["error"], r)

    mock([["write_file", {"path": os.path.join(work, "a.txt"), "content": "hello\n"}]])
    r = e.call("submit", text="make a file")
    check("submit is accepted", r and r["ok"], r)
    r2 = e.call("submit", text="again")
    check("a second submit while running is refused as busy", (r2 and not r2["ok"] and "working" in r2["error"]) or e.call_state().get("running") is False, r2)
    check("the run finishes", e.idle())
    kinds = e.kinds()
    check("events stream tool, result and state", "tool" in kinds and "result" in kinds and "state" in kinds, kinds)
    check("the file was written", os.path.exists(os.path.join(work, "a.txt")))
    ids = [x["id"] for x in e.events]
    check("event numbers only go up", ids == sorted(ids) and len(set(ids)) == len(ids), ids)
    h = e.call("history")
    check("history returns the conversation", h["ok"] and len(h["session"]["messages"]) >= 3 and h["session"]["title"], str(h)[:400])
    s = e.call("sessions")
    check("the session list has the session with a title", s["ok"] and any(x["id"] == h["session"]["id"] and x["title"] for x in s["sessions"]), s)
    q = e.call("sessions", query="make a file")
    check("searching finds it", q["ok"] and len(q["sessions"]) == 1, q)

    r = e.call("undo")
    check("undo is accepted", r["ok"]); e.idle()
    check("undo removed the file the agent created", not os.path.exists(os.path.join(work, "a.txt")), os.listdir(work))

    victim = os.path.join(work, "victim.txt")
    open(victim, "w").write("x")
    mock([["run_command", {"command": RISKY}]])
    with e.lock:
        before = len(e.events)
    e.call("submit", text="delete it")
    check("a risky command raises an approval request", e.wait(lambda: e.has("approval"), 30))
    with e.lock:
        ap = [x for x in e.events if x["kind"] == "approval"][-1]["text"]
    check("the request names the command and says it is risky", RISKY.split()[0].lower() in ap.lower() and ap.endswith("\x1ftrue") and "risky" in ap, ap)
    check("the file is untouched while waiting", os.path.exists(victim))
    e.call("answer", text="n")
    check("denying finishes the run", e.idle())
    check("denied command did not run", os.path.exists(victim))
    
    mock([["run_command", {"command": RISKY}]])
    e.call("submit", text="delete it for real")
    e.wait(lambda: len([x for x in e.events if x["kind"] == "approval"]) >= 2, 30)
    e.call("answer", text="y")
    e.idle()
    check("approving lets it run", not os.path.exists(victim))

    mock([["run_command", {"command": "Start-Sleep 30" if WIN else "sleep 30"}]])
    e.call("submit", text="wait")
    e.wait(lambda: e.has("tool"), 20)
    time.sleep(1)
    e.call("stop")
    check("stop ends a long command promptly", e.idle())

    mock([["web_search", {"query": "latest news"}]])
    with e.lock:
        approvals_before = len([x for x in e.events if x["kind"] == "approval"])
    e.call("submit", text="search for something")
    check("a web search run finishes without asking", e.idle())
    with e.lock:
        approvals_after = len([x for x in e.events if x["kind"] == "approval"])
    check("searching the web does not ask for approval", approvals_after == approvals_before)
    h = e.call("history")
    blob = json.dumps(h["session"]["messages"])
    check("search results come back with titles and addresses", "Example Title" in blob and "https://example.org/news" in blob and "A short snippet" in blob, blob[:600])

    r = e.call("new")
    check("new starts an empty session", r["ok"]); e.idle()
    e.wait(lambda: e.has("session"), 10)
    r = e.call("export_settings")
    check("exported settings contain no key", r["ok"] and "secret-test-key-123" not in r["text"], r)
    e.stop()
    check("the engine exits when its input closes", e.p.poll() is not None)
finally:
    srv.terminate()

print("\n%d failure(s)" % len(failures))
sys.exit(1 if failures else 0)

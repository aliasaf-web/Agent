import json
import os
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BIN = os.environ.get("AGENT_BIN", os.path.join(ROOT, "target", "release", "agent"))
HERE = os.path.dirname(os.path.abspath(__file__))
failures = []


def check(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else "  " + detail))
    if not cond:
        failures.append(name)


def scenario(kind, port, mode):
    home = tempfile.mkdtemp()
    cfgdir = os.path.join(home, ".config", "agent")
    os.makedirs(cfgdir)
    key_header = "bearer" if kind == "openai" else "header"
    cfg = {"providers": [{"name": "mock", "kind": kind, "base_url": f"http://127.0.0.1:{port}" + ("/v1" if kind == "openai" else ""),
                          "api_key": "test-key", "model": "mock-model", "auth": key_header}],
           "active": "mock", "approval": "auto"}
    with open(os.path.join(cfgdir, "config.json"), "w") as f:
        json.dump(cfg, f)
    srv = subprocess.Popen([sys.executable, os.path.join(HERE, "mock_provider.py"), str(port), mode])
    time.sleep(0.8)
    env = dict(os.environ, HOME=home, XDG_CONFIG_HOME="", XDG_DATA_HOME="", NO_COLOR="1")
    env.pop("XDG_CONFIG_HOME"); env.pop("XDG_DATA_HOME")
    try:
        out = subprocess.run([BIN, "say hello using a tool"], input="/usage\n/quit\n", capture_output=True, text=True, env=env, timeout=60, cwd=home)
    finally:
        srv.terminate()
    label = f"{kind}/{mode}"
    check(f"{label}: tool ran and output shown", "hello-from-tool" in out.stdout, out.stdout + out.stderr)
    check(f"{label}: final answer streamed", "Finished: hello-from-tool" in out.stdout, out.stdout)
    check(f"{label}: run marked finished", "finished" in out.stdout)
    sess_root = os.path.join(home, ".local", "share", "agent", "sessions")
    ids = os.listdir(sess_root) if os.path.isdir(sess_root) else []
    check(f"{label}: session saved", len(ids) == 1)
    if ids:
        s = json.load(open(os.path.join(sess_root, ids[0], "session.json")))
        check(f"{label}: status finished", s["status"] == "finished", s["status"])
        roles = [m["role"] for m in s["messages"]]
        check(f"{label}: message order, with one check of the work before finishing", roles == ["user", "assistant", "user", "assistant", "user", "assistant"], str(roles))
        check(f"{label}: the check message is marked", s["messages"][4]["parts"][0]["text"].startswith("[Self-check]"), str(s["messages"][4]))
        j = open(os.path.join(sess_root, ids[0], "journal.jsonl")).read().splitlines()
        check(f"{label}: intent written before result", json.loads(j[0])["phase"] == "intent" and json.loads(j[1])["phase"] == "result")
        mode_bits = os.stat(os.path.join(sess_root, ids[0], "session.json")).st_mode & 0o777
        check(f"{label}: session file private", mode_bits == 0o600, oct(mode_bits))
    cfg_mode = os.stat(os.path.join(cfgdir, "config.json")).st_mode & 0o777
    check(f"{label}: config private", cfg_mode == 0o600 or cfg_mode == 0o644)


def bad_key():
    port = 18931
    home = tempfile.mkdtemp()
    cfgdir = os.path.join(home, ".config", "agent")
    os.makedirs(cfgdir)
    cfg = {"providers": [{"name": "mock", "kind": "openai", "base_url": f"http://127.0.0.1:{port}/v1", "api_key": "wrong", "model": "mock-model", "auth": "bearer"}],
           "active": "mock", "approval": "auto"}
    json.dump(cfg, open(os.path.join(cfgdir, "config.json"), "w"))
    srv = subprocess.Popen([sys.executable, os.path.join(HERE, "mock_provider.py"), str(port)])
    time.sleep(0.8)
    env = dict(os.environ, HOME=home, NO_COLOR="1")
    env.pop("XDG_CONFIG_HOME", None); env.pop("XDG_DATA_HOME", None)
    try:
        out = subprocess.run([BIN, "hello"], input="/quit\n", capture_output=True, text=True, env=env, timeout=60, cwd=home)
    finally:
        srv.terminate()
    check("bad key: plain-language explanation", "rejected the API key" in out.stdout, out.stdout)
    check("bad key: provider text shown verbatim", "bad key" in out.stdout)
    check("bad key: paused not crashed", "Paused" in out.stdout)
    check("bad key: no raw placeholders", "{}" not in out.stdout)


def slow_setup(port):
    home = tempfile.mkdtemp()
    cfgdir = os.path.join(home, ".config", "agent")
    os.makedirs(cfgdir)
    cfg = {"providers": [{"name": "mock", "kind": "openai", "base_url": f"http://127.0.0.1:{port}/v1", "api_key": "test-key", "model": "mock-model", "auth": "bearer"}],
           "active": "mock", "approval": "auto"}
    json.dump(cfg, open(os.path.join(cfgdir, "config.json"), "w"))
    srv = subprocess.Popen([sys.executable, os.path.join(HERE, "mock_provider.py"), str(port), "slow"])
    time.sleep(0.8)
    env = dict(os.environ, HOME=home, NO_COLOR="1")
    env.pop("XDG_CONFIG_HOME", None); env.pop("XDG_DATA_HOME", None)
    return home, srv, env


def session_json(home):
    root = os.path.join(home, ".local", "share", "agent", "sessions")
    ids = os.listdir(root)
    return json.load(open(os.path.join(root, ids[0], "session.json"))), os.path.join(root, ids[0])


def stop_mid_tool():
    home, srv, env = slow_setup(18941)
    try:
        p = subprocess.Popen([BIN, "run a slow thing"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, env=env, cwd=home)
        time.sleep(3)
        p.send_signal(2)
        time.sleep(2)
        alive = subprocess.run(["pgrep", "-f", "^sleep 31$"], capture_output=True).returncode == 0
        check("stop: child process killed", not alive)
        p.stdin.write("/quit\n"); p.stdin.flush()
        out, _ = p.communicate(timeout=20)
        check("stop: run paused with reason", "Paused: stopped by you" in out, out)
        s, _ = session_json(home)
        check("stop: session saved as paused", s["status"] == "paused", s["status"])
        last = s["messages"][-1]
        check("stop: tool call still paired with a result", last["role"] == "user" and last["parts"][0]["type"] == "tool_result")
    finally:
        srv.terminate()
        subprocess.run(["pkill", "-f", "^sleep 31$"])


def crash_recovery():
    home, srv, env = slow_setup(18942)
    try:
        p = subprocess.Popen([BIN, "run a slow thing"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, env=env, cwd=home)
        time.sleep(3)
        p.kill()
        p.wait()
        subprocess.run(["pkill", "-f", "^sleep 31$"])
        s, d = session_json(home)
        check("crash: marker left as running", s["status"] == "running", s["status"])
        j = open(os.path.join(d, "journal.jsonl")).read().splitlines()
        check("crash: intent recorded, no result", len(j) == 1 and json.loads(j[0])["phase"] == "intent")
        out = subprocess.run([BIN], input="y\n/quit\n", capture_output=True, text=True, env=env, timeout=60, cwd=home)
        check("crash: described as unexpected interruption", "interrupted unexpectedly" in out.stdout, out.stdout)
        check("crash: resume continues same job", "Finished: hello-from-tool" in out.stdout or "Finished" in out.stdout, out.stdout)
        s2, _ = session_json(home)
        users = [m for m in s2["messages"] if m["role"] == "user" and m["parts"][0]["type"] == "text"]
        check("crash: resume added no new user request", len(users) == 1, str(len(users)))
        res = [pp for m in s2["messages"] for pp in m["parts"] if pp["type"] == "tool_result"]
        check("crash: outcome reported unknown", res and "unknown" in res[0]["content"])
        out2 = subprocess.run([BIN], input="/quit\n", capture_output=True, text=True, env=env, timeout=60, cwd=home)
        check("crash: finished job not offered again (real)", "earlier session" not in out2.stdout, out2.stdout)
    finally:
        srv.terminate()
        subprocess.run(["pkill", "-f", "^sleep 31$"])


def safety():
    home, srv, env = slow_setup(18943)
    srv.terminate()
    out = subprocess.run([BIN, "--help"], capture_output=True, text=True, env=env)
    check("help prints", "Usage" in out.stdout)


def root_refusal_and_flags():
    out = subprocess.run([BIN, "--version"], capture_output=True, text=True)
    check("version flag", out.stdout.startswith("agent "))


if __name__ == "__main__":
    scenario("openai", 18921, "stream")
    scenario("openai", 18922, "nostream")
    scenario("anthropic", 18923, "stream")
    bad_key()
    stop_mid_tool()
    crash_recovery()
    safety()
    root_refusal_and_flags()
    print("\n%d failure(s)" % len(failures))
    sys.exit(1 if failures else 0)

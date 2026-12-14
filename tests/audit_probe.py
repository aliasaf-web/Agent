import json
import os
import re
import signal
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
BIN = os.environ.get("MERIDIAN_BIN", "/tmp/e2e/meridian")
failures = []


def check(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else "  " + str(detail)[:500]), flush=True)
    if not cond:
        failures.append(name)


def setup(port, mode):
    home = tempfile.mkdtemp()
    os.chmod(home, 0o777)
    cfgdir = os.path.join(home, ".config", "meridian")
    os.makedirs(cfgdir)
    cfg = {"providers": [{"name": "mock", "kind": "openai", "base_url": f"http://127.0.0.1:{port}/v1", "api_key": "test-key", "model": "mock-model", "auth": "bearer"}],
           "active": "mock", "approval": "auto"}
    json.dump(cfg, open(os.path.join(cfgdir, "config.json"), "w"))
    fakebin = os.path.join(home, "fakebin")
    os.makedirs(fakebin)
    sudo = os.path.join(fakebin, "sudo")
    open(sudo, "w").write(f"#!/bin/sh\necho call >> {home}/sudo_calls.log\nexit 1\n")
    os.chmod(sudo, 0o755)
    subprocess.run(["rm", "-rf", "/tmp/audit_work"])
    os.makedirs("/tmp/audit_work")
    os.chmod("/tmp/audit_work", 0o777)
    subprocess.run(["chown", "-R", "tester", home])
    mock = subprocess.Popen([sys.executable, os.path.join(HERE, "mock_provider.py"), str(port), mode])
    time.sleep(0.8)
    env = {"HOME": home, "PATH": fakebin + ":" + os.environ["PATH"], "NO_COLOR": "1"}
    return home, mock, env


def run_cli(home, env, first, stdin="/quit\n", timeout=90):
    cmd = ["runuser", "-u", "tester", "--", "env"] + [f"{k}={v}" for k, v in env.items()] + [BIN, first]
    return subprocess.run(cmd, input=stdin, capture_output=True, text=True, timeout=timeout, cwd=home)


def session(home):
    root = os.path.join(home, ".local", "share", "meridian", "sessions")
    d = os.path.join(root, os.listdir(root)[0])
    return json.load(open(os.path.join(d, "session.json"))), d


def results(s):
    out = []
    for m in s["messages"]:
        for p in m["parts"]:
            if p["type"] == "tool_result":
                out.append(p)
    return out


def all_tools():
    home, mock, env = setup(18981, "alltools")
    try:
        out = run_cli(home, env, "try every tool")
        s, d = session(home)
        r = results(s)
        check("all 17 scripted tool calls got a result", len(r) == 17, len(r))
        check("session finished", s["status"] == "finished", s["status"])
        c = lambda i: r[i]["content"]
        check("write_file wrote the file", "Wrote" in c(0) and not r[0]["is_error"], c(0))
        check("read_file returned numbered lines", "alpha" in c(1) and "beta" in c(1) and "1\t" in c(1), c(1))
        check("edit_file changed the file", "Edited" in c(2), c(2))
        txt = open("/tmp/audit_work/a.txt").read()
        check("file on disk is alpha/gamma", txt == "alpha\ngamma\n", repr(txt))
        check("big command output is paged, not silently cut", "Nothing was deleted" in c(3) and "read_output with id 3" in c(3), c(3)[:300])
        check("tail of big output is still shown", "END-OF-BIG" in c(3))
        check("read_output returns the saved middle", "xxxx" in c(4) and "bytes 45000" in c(4), c(4)[:200])
        check("background process started", "Started in the background" in c(5), c(5))
        check("stop_process stopped it", "Sent stop signals" in c(6), c(6))
        time.sleep(1)
        alive = subprocess.run(["pgrep", "-f", "^sleep 300$"], capture_output=True).returncode == 0
        check("background process is really gone", not alive)
        check("memory_save", "Saved to memory" in c(7), c(7))
        check("memory_list shows it", "audit fact" in c(8), c(8))
        check("memory_delete", "Deleted memory" in c(9), c(9))
        check("fetch_url converted html and dropped scripts", "Audit page" in c(10) and "var secret" not in c(10), c(10))
        check("fetch_url marks content as untrusted data", 'trust="untrusted-data"' in c(10))
        check("instruction-like text in a page was flagged to the user", "instruction-like text" in out.stdout, out.stdout[-400:])
        check("unknown tool gives a readable error", "Unknown tool" in c(11) and r[11]["is_error"], c(11))
        check("missing argument gives a readable error", "Missing required argument" in c(12), c(12))
        check("rm -rf / refused", "Refused" in c(13), c(13))
        check("write to /etc refused", "Refused" in c(14), c(14))
        check("timeout reported", "timed out after 1 seconds" in c(15), c(15))
        check("non-zero exit code reported as failure", "exit code: 3" in c(16) and r[16]["is_error"], c(16))
        calls = open(os.path.join(home, "sudo_calls.log")).read().count("call") if os.path.exists(os.path.join(home, "sudo_calls.log")) else 0
        steps = sum(1 for m in s["messages"] if m["role"] == "assistant")
        print(f"INFO  model calls: {steps}, `sudo -n true` probes spawned: {calls}")
        check("machine detection is not re-run on every model call", calls <= 2, f"{calls} sudo probes for {steps} model calls")
        j = open(os.path.join(d, "journal.jsonl")).read().splitlines()
        intents = sum(1 for l in j if '"intent"' in l)
        check("every tool call has an intent line before it runs", intents == 17 and len(j) == 34, f"{intents} intents, {len(j)} lines")
        check("no private key text in the session files", "test-key" not in open(os.path.join(d, "session.json")).read() and "test-key" not in "\n".join(j))
    finally:
        mock.terminate()
        subprocess.run(["pkill", "-f", "^sleep 300$"])


def stop_during_provider_call():
    home, mock, env = setup(18982, "hang")
    try:
        cmd = ["runuser", "-u", "tester", "--", "env"] + [f"{k}={v}" for k, v in env.items()] + [BIN, "hello"]
        p = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, cwd=home)
        time.sleep(3)
        t0 = time.time()
        subprocess.run(["pkill", "-INT", "-x", "meridian"])
        end = time.time() + 8
        s = None
        while time.time() < end:
            try:
                s, _ = session(home)
                if s["status"] == "paused":
                    break
            except Exception:
                pass
            time.sleep(0.2)
        check("stop works while waiting for the provider", s is not None and s["status"] == "paused", s and s["status"])
        print(f"INFO  stop took {time.time() - t0:.1f}s")
        p.stdin.write("/quit\n")
        p.stdin.flush()
        p.communicate(timeout=15)
    finally:
        mock.terminate()
        subprocess.run(["pkill", "-x", "meridian"])


all_tools()
stop_during_provider_call()
print("\n%d failure(s)" % len(failures))
sys.exit(1 if failures else 0)

import json
import os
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


def setup(port, mode, approval="destructive"):
    home = tempfile.mkdtemp()
    os.chmod(home, 0o777)
    cfgdir = os.path.join(home, ".config", "meridian")
    os.makedirs(cfgdir)
    cfg = {"providers": [{"name": "mock", "kind": "openai", "base_url": f"http://127.0.0.1:{port}/v1", "api_key": "test-key", "model": "mock-model", "auth": "bearer"}],
           "active": "mock", "approval": approval}
    json.dump(cfg, open(os.path.join(cfgdir, "config.json"), "w"))
    fakebin = os.path.join(home, "fakebin")
    os.makedirs(fakebin)
    sudo = os.path.join(fakebin, "sudo")
    open(sudo, "w").write('#!/bin/sh\n[ "$1" = "-n" ] && exit 1\npw=$("$SUDO_ASKPASS" "[sudo] password for tester: ") || { echo "no password given"; exit 1; }\n[ "$pw" = "secret" ] && echo "sudo-ok" || { echo "wrong password"; exit 1; }\n')
    os.chmod(sudo, 0o755)
    subprocess.run(["chown", "-R", "tester", home])
    mock = subprocess.Popen([sys.executable, os.path.join(HERE, "mock_provider.py"), str(port), mode])
    time.sleep(0.8)
    return home, mock


def start(home, first):
    cmd = ["runuser", "-u", "tester", "--", "env", f"HOME={home}", f"PATH={home}/fakebin:" + os.environ["PATH"], "NO_COLOR=1", BIN, first]
    return subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, cwd=home)


def session_text(home):
    root = os.path.join(home, ".local", "share", "meridian", "sessions")
    d = os.path.join(root, os.listdir(root)[0])
    return open(os.path.join(d, "session.json")).read() + open(os.path.join(d, "journal.jsonl")).read(), json.load(open(os.path.join(d, "session.json")))


def send(p, line, wait=2.5):
    p.stdin.write(line + "\n")
    p.stdin.flush()
    time.sleep(wait)


def result_of(s):
    r = [pp for m in s["messages"] for pp in m["parts"] if pp["type"] == "tool_result"]
    return r[0]["content"] if r else ""


def sudo_flow(password, port):
    home, mock = setup(port, "sudo")
    try:
        p = start(home, "use sudo")
        time.sleep(3)
        send(p, "y")
        send(p, password, 3)
        send(p, "/quit", 1)
        out, _ = p.communicate(timeout=20)
        raw, s = session_text(home)
        return out, raw, result_of(s)
    finally:
        mock.terminate()
        subprocess.run(["pkill", "-x", "meridian"])


def fetch_flow(answer, port):
    home, mock = setup(port, "fetch")
    try:
        p = start(home, "fetch it")
        time.sleep(3)
        send(p, answer, 3)
        send(p, "/quit", 1)
        out, _ = p.communicate(timeout=20)
        raw, s = session_text(home)
        return out, result_of(s)
    finally:
        mock.terminate()
        subprocess.run(["pkill", "-x", "meridian"])


out, raw, res = sudo_flow("secret", 18995)
check("sudo asked for the password through the app", "Administrator password needed" in out, out[-400:])
check("the right password let sudo continue", "sudo-ok" in res, res)
check("the password is not in the screen output", "secret" not in out)
check("the password is not in the saved session or journal", "secret" not in raw)
out, raw, res = sudo_flow("", 18996)
check("an empty answer cancels cleanly", "no password given" in res, res)
out, res = fetch_flow("n", 18997)
check("fetching an address on your own computer asks first", "(risky: reaches your own computer or network)" in out, out[-400:])
check("a denied web request fetches nothing", "did not approve this web request" in res, res)
out, res = fetch_flow("y", 18998)
check("an approved web request is fetched", "Audit page" in res, res)
def plain_run(mode, port, first):
    home, mock = setup(port, mode, "auto")
    try:
        p = start(home, first)
        time.sleep(5)
        send(p, "/log", 1)
        send(p, "/quit", 1)
        out, _ = p.communicate(timeout=20)
        root = os.path.join(home, ".local", "share", "meridian", "sessions")
        d = os.path.join(root, os.listdir(root)[0])
        return home, out, json.load(open(os.path.join(d, "session.json")))
    finally:
        mock.terminate()
        subprocess.run(["pkill", "-x", "meridian"])


home, out, s = plain_run("gemini", 18999, "gemini style")
check("Gemini-style reply with two tool calls and no indexes still ran to the end", s["status"] == "finished", (s["status"], out[-600:]))
uses = [pp for m in s["messages"] for pp in m["parts"] if pp["type"] == "tool_use"]
check("both tool calls were kept apart with their own ids", len(uses) == 2 and uses[0]["id"] != uses[1]["id"], uses)
check("the thought signature was kept and sent back", uses and uses[0].get("extra", {}).get("google", {}).get("thought_signature") == "sig-1", uses)
res = [pp["content"] for m in s["messages"] for pp in m["parts"] if pp["type"] == "tool_result"]
check("both commands produced their output", any("first" in r for r in res) and any("second" in r for r in res), res)
home, out, s = plain_run("empty", 19000, "say something")
check("an empty reply is explained with its finish reason", "empty answer (finish reason: stop)" in out, out[-500:])
check("the exact reply was written to the log", "EMPTY REPLY" in open(os.path.join(home, ".local", "share", "meridian", "provider.log")).read())
check("the log never contains the key", "test-key" not in open(os.path.join(home, ".local", "share", "meridian", "provider.log")).read())
print("\n%d failure(s)" % len(failures))
sys.exit(1 if failures else 0)

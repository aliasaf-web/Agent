import json
import os
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
BIN = os.environ.get("MERIDIAN_BIN", "/tmp/e2e/meridian")
DISPLAY = ":99"
failures = []


def check(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else "  " + str(detail)[:500]), flush=True)
    if not cond:
        failures.append(name)


def setup(port, approval, mode=""):
    home = tempfile.mkdtemp()
    os.chmod(home, 0o777)
    cfgdir = os.path.join(home, ".config", "meridian")
    os.makedirs(cfgdir)
    cfg = {"providers": [{"name": "mock", "kind": "openai", "base_url": f"http://127.0.0.1:{port}/v1", "api_key": "test-key", "model": "mock-model", "auth": "bearer"}],
           "active": "mock", "approval": approval}
    json.dump(cfg, open(os.path.join(cfgdir, "config.json"), "w"))
    subprocess.run(["chown", "-R", "tester", home])
    mock = subprocess.Popen([sys.executable, os.path.join(HERE, "mock_provider.py"), str(port)] + ([mode] if mode else []))
    time.sleep(0.8)
    return home, mock


def session(home):
    root = os.path.join(home, ".local", "share", "meridian", "sessions")
    d = os.path.join(root, os.listdir(root)[0])
    return json.load(open(os.path.join(d, "session.json")))


def steering_vs_approval():
    home, mock = setup(18991, "ask")
    try:
        cmd = ["runuser", "-u", "tester", "--", "env", f"HOME={home}", "NO_COLOR=1", BIN, "run it"]
        p = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, cwd=home)
        time.sleep(3)
        p.stdin.write("yes, go ahead and run it please\n")
        p.stdin.flush()
        time.sleep(3)
        s = session(home)
        res = [pp for m in s["messages"] for pp in m["parts"] if pp["type"] == "tool_result"]
        denied = bool(res) and "did not approve" in res[0]["content"]
        check("a typed sentence while waiting for approval is not mistaken for a denial", not denied, res[0]["content"] if res else "no result")
        p.stdin.write("/quit\n")
        p.stdin.flush()
        p.communicate(timeout=15)
    finally:
        mock.terminate()
        subprocess.run(["pkill", "-x", "meridian"])


def output_limit_honesty():
    home = tempfile.mkdtemp()
    os.chmod(home, 0o777)
    cfgdir = os.path.join(home, ".config", "meridian")
    os.makedirs(cfgdir)
    cfg = {"providers": [{"name": "mock", "kind": "anthropic", "base_url": "http://127.0.0.1:18993", "api_key": "test-key", "model": "nolimit", "auth": "header"}], "active": "mock", "approval": "auto"}
    json.dump(cfg, open(os.path.join(cfgdir, "config.json"), "w"))
    subprocess.run(["chown", "-R", "tester", home])
    mock = subprocess.Popen([sys.executable, os.path.join(HERE, "mock_provider.py"), "18993"])
    time.sleep(0.8)
    try:
        cmd = ["runuser", "-u", "tester", "--", "env", f"HOME={home}", "NO_COLOR=1", BIN, "hello"]
        out = subprocess.run(cmd, input="/set output 2048\n/quit\n", capture_output=True, text=True, timeout=30, cwd=home)
        check("no output limit is invented: the app stops and asks for one", "will not guess" in out.stdout and "Paused: an output limit is needed" in out.stdout, out.stdout[-500:])
        saved = json.load(open(os.path.join(cfgdir, "config.json")))
        check("the limit the user sets is saved", saved["providers"][0].get("max_output_tokens") == 2048, saved)
    finally:
        mock.terminate()


def x(*a):
    return subprocess.run(list(a), env=dict(os.environ, DISPLAY=DISPLAY), capture_output=True, text=True)


def stale_click():
    xvfb = subprocess.Popen(["Xvfb", DISPLAY, "-screen", "0", "1280x900x24", "-ac"], stderr=subprocess.DEVNULL)
    time.sleep(1.5)
    home, mock = setup(18992, "ask")
    try:
        app = subprocess.Popen(["runuser", "-u", "tester", "--", "env", f"HOME={home}", f"DISPLAY={DISPLAY}", "GDK_BACKEND=x11", "NO_AT_BRIDGE=1", "GTK_A11Y=none", "dbus-run-session", "--", BIN, "--gui"],
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        win = None
        for _ in range(40):
            ids = x("xdotool", "search", "--name", "Meridian").stdout.split()
            if ids:
                win = ids[-1]
                break
            time.sleep(0.5)
        time.sleep(1)
        x("xdotool", "windowfocus", "--sync", win)
        x("xdotool", "type", "--delay", "25", "run it")
        x("xdotool", "key", "Return")
        time.sleep(3)
        x("xdotool", "key", "Escape")
        time.sleep(2)
        x("xdotool", "key", "Return")
        time.sleep(1)
        x("xdotool", "mousemove", "600", "725", "click", "1")
        x("xdotool", "type", "--delay", "25", "next task")
        x("xdotool", "key", "Return")
        time.sleep(4)
        s = session(home)
        texts = [pp["text"] for m in s["messages"] if m["role"] == "user" for pp in m["parts"] if pp["type"] == "text"]
        check("an old approval click does not leak into the next task as a message", "y" not in texts and "n" not in texts, texts)
        subprocess.run(["pkill", "-x", "meridian"])
    finally:
        mock.terminate()
        xvfb.terminate()


steering_vs_approval()
output_limit_honesty()
stale_click()
print("\n%d failure(s)" % len(failures))
sys.exit(1 if failures else 0)

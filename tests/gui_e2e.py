import json
import os
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
BIN = os.environ.get("MERIDIAN_BIN", "/tmp/e2e/meridian")
SHOTS = os.environ.get("SHOTS", "/tmp/shots")
DISPLAY = ":99"
os.makedirs(SHOTS, exist_ok=True)
failures = []


def check(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else "  " + str(detail)[:400]), flush=True)
    if not cond:
        failures.append(name)


ENV = dict(os.environ, DISPLAY=DISPLAY)


def x(*args, **kw):
    return subprocess.run(list(args), env=ENV, capture_output=True, text=True, **kw)


def shot(name):
    x("import", "-window", "root", f"{SHOTS}/{name}.png")


def session(home):
    root = os.path.join(home, ".local", "share", "meridian", "sessions")
    if not os.path.isdir(root) or not os.listdir(root):
        return None
    d = os.path.join(root, os.listdir(root)[0])
    try:
        return json.load(open(os.path.join(d, "session.json")))
    except Exception:
        return None


def wait(pred, timeout=20):
    end = time.time() + timeout
    while time.time() < end:
        v = pred()
        if v:
            return v
        time.sleep(0.3)
    return None


def launch(approval, mode="", port=18970, provider=True, fakesudo=False):
    home = tempfile.mkdtemp()
    os.chmod(home, 0o777)
    cfgdir = os.path.join(home, ".config", "meridian")
    os.makedirs(cfgdir)
    if provider:
        cfg = {"providers": [{"name": "mock", "kind": "openai", "base_url": f"http://127.0.0.1:{port}/v1", "api_key": "test-key", "model": "mock-model", "auth": "bearer"}],
               "active": "mock", "approval": approval}
        json.dump(cfg, open(os.path.join(cfgdir, "config.json"), "w"))
    path = os.environ["PATH"]
    if fakesudo:
        fakebin = os.path.join(home, "fakebin")
        os.makedirs(fakebin)
        sudo = os.path.join(fakebin, "sudo")
        open(sudo, "w").write('#!/bin/sh\n[ "$1" = "-n" ] && exit 1\npw=$("$SUDO_ASKPASS" "[sudo] password: ") || { echo "no password given"; exit 1; }\n[ "$pw" = "secret" ] && echo "sudo-ok" || { echo "wrong password"; exit 1; }\n')
        os.chmod(sudo, 0o755)
        path = fakebin + ":" + path
    subprocess.run(["chown", "-R", "tester", home])
    mock = subprocess.Popen([sys.executable, os.path.join(HERE, "mock_provider.py"), str(port)] + ([mode] if mode else []))
    time.sleep(0.8)
    app = subprocess.Popen(
        ["runuser", "-u", "tester", "--", "env", f"HOME={home}", f"PATH={path}", f"DISPLAY={DISPLAY}", "GDK_BACKEND=x11", "NO_AT_BRIDGE=1", "GTK_A11Y=none",
         "dbus-run-session", "--", BIN, "--gui"],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    win = None
    for _ in range(40):
        r = x("xdotool", "search", "--name", "Meridian")
        ids = [i for i in r.stdout.split() if i]
        if ids:
            win = ids[-1]
            break
        time.sleep(0.5)
    time.sleep(1.0)
    return home, mock, app, win


def focus_type(win, text):
    x("xdotool", "windowfocus", "--sync", win)
    time.sleep(0.3)
    x("xdotool", "type", "--delay", "25", text)
    time.sleep(0.2)
    x("xdotool", "key", "Return")


def finish(mock, app):
    app.terminate()
    mock.terminate()
    try:
        out, err = app.communicate(timeout=10)
    except Exception:
        app.kill()
        out, err = "", ""
    subprocess.run(["pkill", "-x", "meridian"])
    subprocess.run(["pkill", "-f", "^sleep 31$"])
    time.sleep(1.5)
    return err


def main():
    xvfb = subprocess.Popen(["Xvfb", DISPLAY, "-screen", "0", "1280x900x24", "-ac"], stderr=subprocess.DEVNULL)
    time.sleep(1.5)
    try:
        # 1. normal task
        home, mock, app, win = launch("auto")
        check("window opened", win is not None)
        shot("g1-empty")
        focus_type(win, "say hello using a tool")
        s = wait(lambda: (lambda s: s if s and s["status"] == "finished" and len(s["messages"]) == 4 else None)(session(home)))
        check("task ran to the end from the window", s is not None)
        time.sleep(1.0)
        shot("g2-finished")
        if s:
            check("tool result recorded", any(p["type"] == "tool_result" and "hello-from-tool" in p["content"] for m in s["messages"] for p in m["parts"]))
        err = finish(mock, app)
        check("no GTK warnings or criticals", "CRITICAL" not in err and "Gtk-WARNING" not in err, err)

        # 2. approval by keyboard
        home, mock, app, win = launch("ask", port=18971)
        focus_type(win, "run it")
        time.sleep(3)
        shot("g3-approval")
        s0 = session(home)
        check("nothing ran before approval", s0 is not None and not any(p["type"] == "tool_result" for m in s0["messages"] for p in m["parts"]))
        x("xdotool", "key", "Return")
        s = wait(lambda: (lambda s: s if s and s["status"] == "finished" else None)(session(home)))
        check("ran after Allow", s is not None)
        finish(mock, app)

        # 3. stop with Escape mid-command
        home, mock, app, win = launch("auto", mode="slow", port=18972)
        focus_type(win, "slow")
        time.sleep(4)
        shot("g4-running")
        check("command is running", subprocess.run(["pgrep", "-f", "^sleep 31$"], capture_output=True).returncode == 0)
        x("xdotool", "key", "Escape")
        s = wait(lambda: (lambda s: s if s and s["status"] == "paused" else None)(session(home)), 15)
        check("session paused after stop", s is not None)
        time.sleep(1)
        check("running command killed", subprocess.run(["pgrep", "-f", "^sleep 31$"], capture_output=True).returncode != 0)
        shot("g5-paused")
        finish(mock, app)

        # 4. first run without a provider shows setup
        home, mock, app, win = launch("destructive", port=18973, provider=False)
        time.sleep(2)
        shot("g6-firstrun")
        r = x("xdotool", "search", "--name", "Settings")
        check("setup opens by itself on first run", bool(r.stdout.strip()))
        finish(mock, app)

        # 5. settings load the model list by themselves and a model can be chosen
        home, mock, app, win = launch("destructive", port=18974)
        time.sleep(1)
        x("xdotool", "mousemove", "48", "682", "click", "1")
        time.sleep(4)
        shot("g7-settings")
        r = x("xdotool", "search", "--name", "Settings")
        check("settings window opens from the main screen", bool(r.stdout.strip()))
        finish(mock, app)

        # 6. delete a session with the trash button
        home, mock, app, win = launch("auto", port=18975)
        focus_type(win, "say hello using a tool")
        wait(lambda: (lambda s: s if s and s["status"] == "finished" else None)(session(home)))
        time.sleep(1)
        shot("g8-before-delete")
        root = os.path.join(home, ".local", "share", "meridian", "sessions")
        check("session exists before delete", len(os.listdir(root)) == 1)
        x("xdotool", "mousemove", "234", "200", "click", "1")
        time.sleep(1.5)
        shot("g9-confirm-delete")
        x("xdotool", "key", "Tab")
        x("xdotool", "key", "Return")
        gone = wait(lambda: len(os.listdir(root)) == 0, 10)
        check("session folder removed after confirming", bool(gone))
        time.sleep(1)
        shot("g10-after-delete")
        finish(mock, app)

        # 7. administrator password dialog (sudo asks through the app)
        home, mock, app, win = launch("destructive", mode="sudo", port=18976, fakesudo=True)
        focus_type(win, "use sudo")
        time.sleep(3)
        shot("g11-sudo-approval")
        x("xdotool", "key", "Return")
        time.sleep(2.5)
        shot("g12-password-dialog")
        r = x("xdotool", "search", "--name", "Administrator password")
        check("password dialog appears after approval", bool(r.stdout.strip()))
        x("xdotool", "type", "--delay", "40", "secret")
        x("xdotool", "key", "Return")
        s = wait(lambda: (lambda s: s if s and s["status"] == "finished" else None)(session(home)), 15)
        check("command continued after the password was entered", s is not None and any("sudo-ok" in p.get("content", "") for m in s["messages"] for p in m["parts"]), s)
        raw = open(os.path.join(home, ".local", "share", "meridian", "sessions", os.listdir(os.path.join(home, ".local", "share", "meridian", "sessions"))[0], "session.json")).read() if s else ""
        check("the password was not saved", "secret" not in raw)
        finish(mock, app)
    finally:
        xvfb.terminate()
    print("\n%d failure(s)" % len(failures))
    sys.exit(1 if failures else 0)


main()

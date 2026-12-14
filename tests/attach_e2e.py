"""Attachments (terminal): images, text files, refusals, retry keeps them, history."""
import base64, json, os, subprocess, sys, tempfile, time, glob

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BIN = os.environ.get("MERIDIAN_BIN", os.path.join(ROOT, "target", "release", "meridian"))
HERE = os.path.dirname(os.path.abspath(__file__))
PORT = 18984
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
APPKEY = "test-key"
json.dump({"providers": [{"name": "mock", "kind": "openai", "base_url": f"http://127.0.0.1:{PORT}/v1", "api_key": APPKEY, "model": "m", "auth": "bearer"}],
           "active": "mock", "approval": "auto"}, open(cfgdir + "/config.json", "w"))
env = {k: v for k, v in os.environ.items() if k.lower() not in ("http_proxy", "https_proxy", "all_proxy")}
env.update(HOME=home, NO_COLOR="1", MOCK_SCRIPT=home + "/script.json", MOCK_LOG=home + "/requests.jsonl")
json.dump([], open(home + "/script.json", "w"))

PNG = bytes([0x89, 0x50, 0x4E, 0x47, 0x0D, 0x0A, 0x1A, 0x0A]) + b"fake-picture-bytes"
open(work + "/pic.png", "wb").write(PNG)
open(work + "/renamed.txt", "wb").write(PNG)          # an image with the wrong name
open(work + "/notes.txt", "w").write("Meeting notes: ship on Friday.\nPassword=hunter2hunter2\n")
open(work + "/app.bin", "wb").write(bytes(range(256)) * 4)
open(work + "/big.txt", "w").write("x" * 150000)
open(work + "/huge.png", "wb").write(PNG + b"0" * (5 * 1024 * 1024))


def app(args, stdin="/quit\n"):
    srv = subprocess.Popen([sys.executable, os.path.join(HERE, "mock_provider.py"), str(PORT), "script"], env=env)
    time.sleep(0.8)
    try:
        r = subprocess.run([BIN] + args, input=stdin, capture_output=True, text=True, env=env, timeout=90, cwd=work)
    finally:
        srv.terminate()
        srv.wait()
    return r.stdout + r.stderr


def requests():
    p = home + "/requests.jsonl"
    return [json.loads(l) for l in open(p)] if os.path.exists(p) else []


def newest():
    fs = glob.glob(home + "/.local/share/meridian/sessions/*/session.json")
    return sorted((json.load(open(f)) for f in fs), key=lambda s: s["updated"], reverse=True)[0]


def last_user(req):
    return [m for m in req["messages"] if m["role"] == "user"][-1]["content"]


out = app(["--attach", "pic.png", "--attach", "notes.txt", "What is in these?"])
reqs = requests()
c = last_user(reqs[-1])
img = [x for x in c if x["type"] == "image_url"]
check("image: sent as a picture with the right data", len(img) == 1 and img[0]["image_url"]["url"] == "data:image/png;base64," + base64.b64encode(PNG).decode(), c)
txt = " ".join(x["text"] for x in c if x["type"] == "text")
check("text file: content is sent with its name", "[Attached file: notes.txt]" in txt and "ship on Friday" in txt and "What is in these?" in txt, txt)
check("text file: not masked unless it holds the app's own key", "hunter2hunter2" in txt)
s = newest()
parts = s["messages"][0]["parts"]
img_parts = [p for p in parts if p["type"] == "image"]
check("session: stores the typed text first, the attached text and the picture", parts[0]["text"] == "What is in these?" and len(img_parts) == 1 and os.path.exists(img_parts[0]["file"]) and any(p["type"] == "text" and p["text"].startswith("[Attached file: notes.txt]") for p in parts), parts)
check("session: title comes from what was typed", s["title"] == "What is in these?", s["title"])

out = app(["--attach", "renamed.txt", "Look"])
c = last_user(requests()[-1])
check("image: recognised by content, not by file name", any(x["type"] == "image_url" for x in c), c)

out = app([], stdin="/attach pic.png\n/attach\n/attach clear\n/attach\n/quit\n")
check("/attach: lists and clears pending files", "Will be sent with your next message: pic.png" in out and "Nothing attached" in out, out)

out = app(["--attach", "app.bin", "Check this"])
check("binary file: refused with advice and nothing sent", "not an image or a text file" in out and "Nothing was sent" in out, out)
n = len(requests())
out = app(["--attach", "huge.png", "Check this"])
check("big image: refused", "larger than 5 MB" in out and len(requests()) == n, out)
out = app(["--attach", "nope.txt", "Check this"])
check("missing file: refused", "not a file I can find" in out, out)
cfgfile = cfgdir + "/config.json"
out = app(["--attach", cfgfile, "Send it"])
check("the app's own settings can never be attached", "app's own records" in out and APPKEY not in json.dumps(requests()[-1]["messages"]), out)

app(["--attach", "big.txt", "Read this"])
c = last_user(requests()[-1])
txt = " ".join(x["text"] if isinstance(x, dict) else x for x in (c if isinstance(c, list) else [{"text": c}]))
check("long text file: cut with a note", "Only the first 100000 characters" in txt and txt.count("x") <= 100000 + 50, len(txt))

# retry keeps attachments
app(["--attach", "pic.png", "First look"])
num = None
out = app([], stdin="/sessions\n/quit\n")
import re
num = [re.search(r"(\d+)\s+\d{4}-", l).group(1) for l in out.splitlines() if "First look" in l][0]
before = len(requests())
out = app([], stdin=f"/resume {num}\n/retry\ny\n/quit\n")
c = last_user(requests()[-1])
check("retry: the picture goes again with the message", len(requests()) > before and any(x["type"] == "image_url" for x in c), out)
out = app([], stdin=f"/resume {num}\n/edit 1 Second look\ny\n/quit\n")
c = last_user(requests()[-1])
t = " ".join(x["text"] for x in c if x["type"] == "text")
check("edit: new text, picture kept", "Second look" in t and any(x["type"] == "image_url" for x in c), c)

# duplicate copies pictures
out = app([], stdin=f"/duplicate {num}\n/quit\n")
dups = [x for x in [json.load(open(f)) for f in glob.glob(home + "/.local/share/meridian/sessions/*/session.json")] if x["title"].startswith("Copy of")]
ok = bool(dups) and all(os.path.exists(p["file"]) and dups[0]["id"] in p["file"] for m in dups[0]["messages"] for p in m["parts"] if p["type"] == "image")
check("duplicate: the copy has its own picture files", ok, dups[:1])

print("\n%d failed" % len(failures) if failures else "\nall passed")
sys.exit(1 if failures else 0)

"""A newer OpenAI model that wants max_completion_tokens instead of max_tokens still works."""
import json, os, subprocess, sys, tempfile, time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BIN = os.environ.get("AGENT_BIN", os.path.join(ROOT, "target", "release", "agent"))
HERE = os.path.dirname(os.path.abspath(__file__))
PORT = 18996
failures = []


def check(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else "  " + str(detail)[:900]))
    if not cond:
        failures.append(name)


home = tempfile.mkdtemp(dir=os.path.expanduser("~"))
work = os.path.join(home, "work")
os.makedirs(work)
cfgdir = os.path.join(home, ".config", "agent")
os.makedirs(cfgdir)
json.dump({"providers": [{"name": "mock", "kind": "openai", "base_url": f"http://127.0.0.1:{PORT}/v1", "api_key": "test-key", "model": "m", "auth": "bearer", "max_output_tokens": 1000}],
           "active": "mock", "approval": "auto"}, open(cfgdir + "/config.json", "w"))
log = home + "/requests.log"
env = {k: v for k, v in os.environ.items() if k.lower() not in ("http_proxy", "https_proxy", "all_proxy")}
env.update(HOME=home, NO_COLOR="1", MOCK_NEW_OPENAI="1", MOCK_LOG=log)
srv = subprocess.Popen([sys.executable, os.path.join(HERE, "mock_provider.py"), str(PORT)], env=env)
time.sleep(0.8)
try:
    out = subprocess.run([BIN, "go"], input="/quit\n", capture_output=True, text=True, env=env, cwd=work, timeout=60)
finally:
    srv.terminate()
reqs = [json.loads(l) for l in open(log)]
check("the first request used max_tokens and was refused", "max_tokens" in reqs[0], reqs[0].keys())
check("the retry used max_completion_tokens with the same value", reqs[1].get("max_completion_tokens") == 1000 and "max_tokens" not in reqs[1], reqs[1].keys())
check("the task still finished", "Finished: hello-from-tool" in out.stdout, out.stdout[-400:])
print("\n%d failure(s)" % len(failures))
sys.exit(1 if failures else 0)

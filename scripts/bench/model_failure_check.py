#!/usr/bin/env python3 -I
"""Model failure handling against a running standard-mode instance: the model process is killed (SIGKILL) while a task is being worked on.
Expected: the task ends FAILED with a plain explanation (no traceback), nothing is applied or changed in the project original, the API keeps serving,
and the health endpoint reports the model as offline. Then a MALFORMED-REPLY check is done offline by the unit tests (test_product_modules).
Env: INTERLLM_URL BENCH_USER BENCH_PASS SELF_PROJECT SELF_ORIGINAL MODEL_RUN_DIR (this instance's private model-run dir)  MODE=worker|all
  worker: kill only the inference worker inside the sandbox (a crash of the model itself); all: kill every process of the sandbox.   Usage: model_failure_check.py PROMPT"""
import hashlib, json, os, signal, sys, time, urllib.request, http.cookiejar
from pathlib import Path

B = os.environ.get("INTERLLM_URL", "http://127.0.0.1:8100"); cj = http.cookiejar.CookieJar(); op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj))


def call(p, m="GET", b=None, csrf=None):
    h = {"content-type": "application/json"}
    if csrf: h["x-csrf-token"] = csrf
    r = urllib.request.Request(B + "/api" + p, method=m, headers=h, data=json.dumps(b).encode() if b is not None else None)
    try:
        with op.open(r, timeout=30) as x: return x.status, json.load(x)
    except urllib.error.HTTPError as e: return e.code, json.loads(e.read() or b"{}")


def ok(c, m): print(("ok   " if c else "FAIL ") + m); (c or sys.exit(1))


def tree(root):
    h = hashlib.sha256()
    for p in sorted(root.rglob("*")):
        if p.is_file() and ".git" not in p.parts: h.update(str(p).encode()); h.update(p.read_bytes())
    return h.hexdigest()


orig = Path(os.environ["SELF_ORIGINAL"]); before = tree(orig)
def sandbox_pids(mark):
    """Processes of THIS instance's model sandbox: a bwrap whose command line names its private run directory, and everything below it."""
    me, kids, roots = os.getuid(), {}, []
    for d in filter(str.isdigit, os.listdir("/proc")):
        try:
            pr = Path("/proc") / d; cmd = (pr / "cmdline").read_bytes(); ppid = int((pr / "stat").read_text().rsplit(")", 1)[1].split()[1])
            kids.setdefault(ppid, []).append((int(d), cmd))
            if pr.stat().st_uid == me and os.path.basename(os.readlink(pr / "exe")) == "bwrap" and mark in cmd: roots.append(int(d))
        except (OSError, ValueError, IndexError): continue
    out, todo = {}, list(roots)
    for r in roots: out[r] = b"bwrap"
    while todo:
        for k, cmd in kids.get(todo.pop(), []): out[k] = cmd; todo.append(k)
    return out


MODE = os.environ.get("MODE", "worker"); procs = sandbox_pids(os.environ["MODEL_RUN_DIR"].encode()); ok(bool(procs), f"found the model sandbox ({len(procs)} processes)")
_, me = call("/auth/login", "POST", {"username": os.environ["BENCH_USER"], "password": os.environ["BENCH_PASS"]}); csrf = me["csrf"]
proj = next(p["id"] for p in call("/projects")[1] if p["name"] == os.environ["SELF_PROJECT"])
tid = call("/tasks", "POST", {"project_id": proj, "prompt": sys.argv[1]}, csrf)[1]["id"]
t0 = time.time()
while time.time() - t0 < 60 and call(f"/tasks/{tid}")[1]["state"] not in ("RUNNING", "FAILED", "AWAITING_APPROVAL", "COMPLETED"): time.sleep(0.5)
time.sleep(8); st = call(f"/tasks/{tid}")[1]["state"]; ok(st == "RUNNING", f"task is being worked on when the model is killed (state {st})")
procs = sandbox_pids(os.environ["MODEL_RUN_DIR"].encode())
victims = [p for p, c in procs.items() if b"--alias" in c] if MODE == "worker" else list(procs)
ok(bool(victims), f"mode {MODE}: {len(victims)} process(es) selected while the task runs")
[os.kill(v, signal.SIGKILL) for v in victims]; print("killed", len(victims), "model process(es), mode", MODE)
t1 = time.time()
while time.time() - t1 < 240 and call(f"/tasks/{tid}")[1]["state"] == "RUNNING": time.sleep(1)
t = call(f"/tasks/{tid}")[1]
ok(t["state"] == "FAILED", f"task ended FAILED within {time.time() - t1:.0f}s (state {t['state']})")
err = t.get("error") or ""; print("   error text:", err[:160])
ok(bool(err) and "Traceback" not in err and "model" in err.lower() and "Nothing was changed" in err, "the error is a plain sentence that names the model and says nothing was changed")
ok(call("/auth/me")[0] == 200, "the API still serves requests")
sh = call("/system/health")[1]; mh = sh.get("model", sh) if isinstance(sh, dict) else {}
print("   model health:", {k: mh.get(k) for k in ("status", "detail", "isolation")})
if MODE == "all": ok(mh.get("status") in ("offline", "loading"), "system health reports the model as not ready")
else: ok(mh.get("status") in ("ready", "loading", "offline"), "system health still answers (the router reloads a crashed worker on demand)")
ok(tree(orig) == before, "project original untouched")
print("MODEL FAILURE HANDLING PASS")

#!/usr/bin/env python3 -I
"""S27 - InterLLM edits a COPY of its own source as an ordinary project. Verifies, against a running standard-mode instance:
  * the task reaches review with only the expected file changed;
  * after a human-signed approval only that file changes in the project's original;
  * the installed read-only runtime and the real checkout are byte-for-byte unchanged (hash before == after).
Env: INTERLLM_URL BENCH_USER BENCH_PASS  SELF_PROJECT (project name)  SELF_ORIGINAL (the project's original directory)  RUNTIME_DIR (installed runtime, read-only)
     CHECKOUT (the real source checkout)  SIGN_CMD (JSON list: argv that signs a proposal file; gets PROPOSAL OUT appended)   Usage: self_edit_check.py PROMPT EXPECTED_FILE"""
import hashlib, json, os, subprocess, sys, time, urllib.request, http.cookiejar
from pathlib import Path

B = os.environ.get("INTERLLM_URL", "http://127.0.0.1:8100"); cj = http.cookiejar.CookieJar(); op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj))


def call(p, m="GET", b=None, csrf=None):
    h = {"content-type": "application/json"}
    if csrf: h["x-csrf-token"] = csrf
    r = urllib.request.Request(B + "/api" + p, method=m, headers=h, data=json.dumps(b).encode() if b is not None else None)
    try:
        with op.open(r, timeout=60) as x: return x.status, json.load(x)
    except urllib.error.HTTPError as e: return e.code, json.loads(e.read() or b"{}")


def tree_hash(root: Path, skip=(".git", "__pycache__", "node_modules", ".venv", "data")):
    h = hashlib.sha256()
    for p in sorted(root.rglob("*")):
        if any(x in p.parts for x in skip) or not p.is_file(): continue
        h.update(str(p.relative_to(root)).encode()); h.update(hashlib.sha256(p.read_bytes()).digest())
    return h.hexdigest()


def ok(c, m): print(("ok   " if c else "FAIL ") + m); (c or sys.exit(1))


prompt, expected = sys.argv[1], sys.argv[2]
orig, runtime, checkout = Path(os.environ["SELF_ORIGINAL"]), Path(os.environ["RUNTIME_DIR"]), Path(os.environ["CHECKOUT"])
def files_hash(root: Path):
    return {str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest() for p in root.rglob("*") if p.is_file() and ".git" not in p.parts and "__pycache__" not in p.parts}


before = {"runtime": tree_hash(runtime), "checkout": tree_hash(checkout), "orig": tree_hash(orig)}; orig_files = files_hash(orig)
writable = [str(p) for p in runtime.rglob("*") if p.is_file() and os.access(p, os.W_OK)]
ok(not writable, f"installed runtime has no writable file ({len(writable)} found)")
_, me = call("/auth/login", "POST", {"username": os.environ["BENCH_USER"], "password": os.environ["BENCH_PASS"]}); csrf = me["csrf"]
pid = next(p["id"] for p in call("/projects")[1] if p["name"] == os.environ["SELF_PROJECT"])
tid = call("/tasks", "POST", {"project_id": pid, "prompt": prompt}, csrf)[1]["id"]; t0 = time.time()
while time.time() - t0 < 600:
    st = call(f"/tasks/{tid}")[1]["state"]
    if st in ("AWAITING_APPROVAL", "FAILED", "COMPLETED", "BLOCKED"): break
    time.sleep(2)
ok(st == "AWAITING_APPROVAL", f"task reached review (state {st})")
prop = call(f"/tasks/{tid}/proposal")[1]; files = [c["path"] for c in prop["changes"]]
ok(files == [expected], f"proposal changes exactly {expected} (got {files})")
ok(tree_hash(orig) == before["orig"], "project original untouched while awaiting approval")
pf, af = Path(os.environ.get("TMPDIR", "/tmp")) / f"s27-{tid}.proposal.json", Path(os.environ.get("TMPDIR", "/tmp")) / f"s27-{tid}.approval.json"
pf.write_text(json.dumps(prop)); subprocess.run([*json.loads(os.environ["SIGN_CMD"]), str(pf), str(af)], check=True, timeout=180)
r = call(f"/tasks/{tid}/approve", "POST", {"digest": prop["digest"], "approval": json.loads(af.read_text())}, csrf); pf.unlink(); af.unlink()
ok(r[0] == 200, f"signed approval accepted (HTTP {r[0]})")
now = files_hash(orig); changed = sorted(k for k in set(now) | set(orig_files) if now.get(k) != orig_files.get(k))
ok(changed == [expected], f"only the approved file changed in the project original (changed: {changed})")
ok(tree_hash(runtime) == before["runtime"], "installed read-only runtime byte-for-byte unchanged")
ok(tree_hash(checkout) == before["checkout"], "the real source checkout byte-for-byte unchanged")
print("S27 PASS; new content of", expected, "has", len((orig / expected).read_text().splitlines()), "lines")

"""Acceptance driver for an INSTALLED InterLLM (API level, real model, real signing through ./interllm approve sign). Applies approved changes to the projects it uses: point it ONLY at disposable synthetic projects.
env: ILL (path to ./interllm in the extracted source), INTERLLM_HOME, USER_, PASS_, KEYPASS, WORK (dir with fixtures), PTY (ptyrun.py), OUT (json), ONLY (comma list)."""
import hashlib, http.cookiejar, json, os, subprocess, time, urllib.request
from pathlib import Path

URL = "http://127.0.0.1:8100"; ILL = os.environ["ILL"]; WORK = Path(os.environ["WORK"]); PTY = os.environ["PTY"]
cj = http.cookiejar.CookieJar(); op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj)); csrf = ""
results = []


def call(path, method="GET", body=None, raw=False):
    req = urllib.request.Request(URL + "/api" + path, method=method, data=None if body is None else json.dumps(body).encode(), headers={"content-type": "application/json", "x-csrf-token": csrf, "origin": URL})
    try:
        with op.open(req, timeout=120) as r:
            b = r.read(); return r.status, (b if raw else json.loads(b or b"null"))
    except urllib.error.HTTPError as e:
        try: return e.code, json.loads(e.read())
        except Exception: return e.code, None


def rec(name, ok, detail=""):
    results.append({"name": name, "ok": bool(ok), "detail": detail}); print(("PASS " if ok else "FAIL ") + name + (" - " + detail if detail else ""), flush=True)


def tree_hash(root):
    h = hashlib.sha256()
    for p in sorted(Path(root).rglob("*")):
        if ".git" in p.parts: continue
        if p.is_file(): h.update(str(p.relative_to(root)).encode()); h.update(p.read_bytes())
    return h.hexdigest()


def sign(prop_file, original, out):
    d = json.load(open(prop_file))["digest"][:12]; kp = os.environ["KEYPASS"]
    r = subprocess.run(["python3", PTY, "90", f"Passphrase: *$={kp}", f"to APPROVE, anything else cancels: *$={d}", "--", ILL, "approve", "sign", prop_file, "--original", str(original), "--out", str(out)], capture_output=True, text=True)
    return Path(out).exists() and r.returncode == 0, r.stdout[-300:]


def wait(tid, states=("AWAITING_APPROVAL", "COMPLETED", "FAILED", "BLOCKED", "CANCELLED", "TIMED_OUT"), limit=600):
    t0 = time.time()
    while time.time() - t0 < limit:
        s = call(f"/tasks/{tid}")[1]
        if s["state"] in states: return s, time.time() - t0
        time.sleep(1)
    return s, time.time() - t0


def project_id(name): return next(p["id"] for p in call("/projects")[1] if p["name"] == name)


def task(name, proj, prompt, expect, action, check=None, undo=False):
    root = WORK / proj; before = tree_hash(root); pid = project_id(proj)
    st, t = call("/tasks", "POST", {"project_id": pid, "prompt": prompt}); tid = t["id"]; s, secs = wait(tid)
    files = []
    if s["state"] == "AWAITING_APPROVAL":
        prop = call(f"/tasks/{tid}/proposal")[1]; files = sorted(c["path"] for c in prop["changes"])
    ok_files = files == sorted(expect)
    rec(f"{name}: proposal changes exactly {sorted(expect)}", ok_files, f"state={s['state']} files={files} {secs:.0f}s tokens/s≈{(s['stats'].get('completion_tokens') or 0)/max(secs,1):.1f}")
    if s["state"] != "AWAITING_APPROVAL": return tid
    rec(f"{name}: original untouched while awaiting approval", tree_hash(root) == before)
    if action == "reject":
        st, _ = call(f"/tasks/{tid}/reject", "POST", {"digest": prop["digest"]}); rec(f"{name}: reject keeps the original byte-identical", st == 200 and tree_hash(root) == before)
        return tid
    pf = WORK / f"{proj}.proposal.json"; af = WORK / f"{proj}.approval.json"; pf.write_text(json.dumps(prop)); af.unlink(missing_ok=True)
    ok, out = sign(str(pf), root, af); rec(f"{name}: terminal signing with the approval key", ok, "" if ok else out)
    if not ok: return tid
    st, r = call(f"/tasks/{tid}/approve", "POST", {"digest": prop["digest"], "approval": json.load(open(af))}); rec(f"{name}: signed approval applies", st == 200, f"http {st}")
    after = tree_hash(root); rec(f"{name}: original changed after approval", after != before)
    if check: rec(f"{name}: content check", check(root))
    st, r2 = call(f"/tasks/{tid}/approve", "POST", {"digest": prop["digest"], "approval": json.load(open(af))}); rec(f"{name}: replaying the same approval is refused", st in (409, 400, 422), f"http {st}")
    for fmt in ("md", "json", "html"):
        st, b = call(f"/tasks/{tid}/export?format={fmt}", raw=True); rec(f"{name}: export {fmt}", st == 200 and len(b) > 100)
    if undo:
        st, up = call(f"/tasks/{tid}/undo-proposal"); uf = WORK / f"{proj}.undo.json"; ua = WORK / f"{proj}.undo-approval.json"; uf.write_text(json.dumps(up)); ua.unlink(missing_ok=True)
        ok, out = sign(str(uf), root, ua); rec(f"{name}: undo proposal signed", ok, "" if ok else out)
        if ok:
            st, r3 = call(f"/tasks/{tid}/undo", "POST", {"approval": json.load(open(ua))}); rec(f"{name}: undo restores the original exactly", st == 200 and tree_hash(root) == before, f"http {st}")
    return tid


if __name__ == "__main__":
    st, j = call("/auth/login", "POST", {"username": os.environ["USER_"], "password": os.environ["PASS_"]}); csrf = j["csrf"]; rec("login", st == 200)
    st, _ = call("/auth/login", "POST", {"username": os.environ["USER_"], "password": "wrong password here"}); rec("wrong password refused", st == 401)
    only = set(filter(None, os.environ.get("ONLY", "").split(",")))
    plan = {
        "py": lambda: task("python project", "py_shop", "In shop/cart.py add a method remove(self, name) to Cart that deletes an item by name. Do not change add or total.", ["shop/cart.py"], "approve", lambda r: "def remove" in (r / "shop/cart.py").read_text() and "def total" in (r / "shop/cart.py").read_text(), undo=True),
        "js": lambda: task("javascript project", "js_app", "In src/util.js add a function capitalize(text) that returns the text with its first letter in upper case. Do not change the other functions.", ["src/util.js"], "approve", lambda r: "capitalize" in (r / "src/util.js").read_text() and "slugify" in (r / "src/util.js").read_text()),
        "docs": lambda: task("documentation-only project", "docs_only", "In README.md add a short Contributing section at the end. Keep all existing text.", ["README.md"], "reject"),
        "plain": lambda: task("plain directory (no git)", "plain_dir", "In tool.py add a function clamp(value, low, high) that limits value to the range. Do not change the other functions.", ["tool.py"], "approve", lambda r: "def clamp" in (r / "tool.py").read_text() and "def mean" in (r / "tool.py").read_text()),
        "nested": lambda: task("nested multi-file project", "nested_tasklog", "Add a method count(self) to the store class in tasklog/store.py returning the number of stored tasks, and mention it in README.md.", ["README.md", "tasklog/store.py"], "approve", lambda r: "def count" in (r / "tasklog/store.py").read_text()),
        "self": lambda: task("copy of InterLLM itself", "selfcopy", "In backend/app/mfa.py add a function is_expired(created_at, now, ttl) that returns True when now - created_at is greater than ttl. Do not change anything else.", ["backend/app/mfa.py"], "approve", lambda r: "def is_expired" in (r / "backend/app/mfa.py").read_text()),
        "explain": lambda: task("explain-only request", "py_shop", "Explain how this repository works. Do not modify any files.", [], "reject"),
    }
    for k, f in plan.items():
        if only and k not in only: continue
        try: f()
        except Exception as e: rec(f"{k}: harness error", False, repr(e)[:200])
    Path(os.environ.get("OUT", "accept.json")).write_text(json.dumps(results, indent=1))
    print(f"{sum(r['ok'] for r in results)}/{len(results)} checks passed")

"""Live security checks against a RUNNING installation (read-only apart from logging in and out). env: INTERLLM_HOME USER_ PASS_ WORK (a directory with synthetic projects named py_shop and js_app, as in acceptance_api.py)"""
import http.client, json, os, re, sqlite3, stat, subprocess, urllib.parse
from pathlib import Path

MARKER = "synthetic-" + "credential-0001"        # assembled at run time so this file never contains the string it searches for
H = Path(os.environ["INTERLLM_HOME"]); WORK = Path(os.environ["WORK"]); res = []
def rec(n, ok, d=""): res.append((n, bool(ok), d)); print(("PASS " if ok else "FAIL ") + n + (" - " + d if d else ""), flush=True)

def req(method, path, body=None, headers=None, cookie=None, csrf=None, host="127.0.0.1:8100", raw_body=None):
    c = http.client.HTTPConnection("127.0.0.1", 8100, timeout=60); h = {"Host": host}; h.update(headers or {})
    if cookie: h["Cookie"] = cookie
    if csrf: h["X-CSRF-Token"] = csrf
    data = raw_body if raw_body is not None else (json.dumps(body).encode() if body is not None else None)
    if data is not None: h.setdefault("Content-Type", "application/json")
    c.request(method, path, body=data, headers=h); r = c.getresponse(); b = r.read(); hd = {k.lower(): v for k, v in r.getheaders()}; c.close(); return r.status, hd, b

def login(pw=None):
    s, hd, b = req("POST", "/api/auth/login", {"username": os.environ["USER_"], "password": pw or os.environ["PASS_"]})
    return s, hd, (json.loads(b) if s == 200 else None)

# listeners ---------------------------------------------------------------------------------------------------------
pids = {int(m.group(1)) for line in subprocess.run(["ps", "-eo", "pid,args"], capture_output=True, text=True).stdout.splitlines() if str(H) in line for m in [re.match(r"\s*(\d+)", line)] if m}
ss = subprocess.run(["ss", "-ltnpH"], capture_output=True, text=True).stdout
ours = [l for l in ss.splitlines() if any(f"pid={p}," in l for p in pids)]
rec("only loopback listeners belong to this installation", ours and all(l.split()[3].startswith(("127.0.0.1:", "[::1]:")) for l in ours), "; ".join(l.split()[3] for l in ours))
rec("no wildcard listener on the application port", not any(l.split()[3] in ("0.0.0.0:8100", "*:8100", "[::]:8100") for l in ss.splitlines()))
est = subprocess.run(["ss", "-tnpH"], capture_output=True, text=True).stdout
ext = [l for l in est.splitlines() if any(f"pid={p}," in l for p in pids) and not re.search(r"\s(127\.0\.0\.1|\[::1\]):\d+\s+(127\.0\.0\.1|\[::1\]):\d+", l)]
rec("no non-loopback connection from any InterLLM process", not ext, f"{len(ext)} found")

# browser / HTTP protections --------------------------------------------------------------------------------------
s, hd, b = req("GET", "/api/auth/status", host="evil.example"); rec("foreign Host header refused (421)", s == 421, str(s))
s, hd, b = req("GET", "/api/auth/status", host="127.0.0.1:8100.evil.example"); rec("look-alike Host header refused (421)", s == 421, str(s))
s, hd, b = req("GET", "/api/projects"); rec("unauthenticated API call refused", s == 401, str(s))
s, hd, j = login("definitely not the password"); rec("wrong password refused", s == 401)
s, hd, j = login(); cookie = hd.get("set-cookie", "").split(";")[0]; csrf = j["csrf"]; sc = hd.get("set-cookie", "")
rec("session cookie is HttpOnly and SameSite=Strict", "HttpOnly" in sc and "SameSite=strict" in sc.replace("Strict", "strict"), re.sub(r"=[^;]+", "=…", sc, count=1))
for k in ("content-security-policy", "x-content-type-options", "x-frame-options", "referrer-policy", "cache-control"): rec(f"response header {k}", k in hd, hd.get(k, "")[:60])
s, hd2, b = req("GET", "/"); rec("UI page carries a restrictive CSP", "default-src 'self'" in hd2.get("content-security-policy", "") and "frame-ancestors 'none'" in hd2.get("content-security-policy", ""))
s, hd3, b = req("OPTIONS", "/api/projects", headers={"Origin": "http://evil.example", "Access-Control-Request-Method": "GET"}); rec("no CORS grant to a foreign origin", "access-control-allow-origin" not in hd3)
s, hd3, b = req("POST", "/api/auth/logout", cookie=cookie, csrf=csrf, headers={"Origin": "http://evil.example"}); rec("cross-origin state-changing request refused", s == 403, str(s))
s, hd3, b = req("POST", "/api/tasks/none/cancel", cookie=cookie, headers={"Origin": "http://127.0.0.1:8100"}, body={}); rec("missing CSRF token refused", s in (403, 401, 422) and s != 200, str(s))
s, hd3, b = req("POST", "/api/tasks", cookie=cookie, csrf=csrf, raw_body=b"x" * 70000, headers={"Content-Length": "70000"}); rec("oversized request body refused", s == 413, str(s))
s, hd3, b = req("GET", "/api/does-not-exist", cookie=cookie); rec("unknown API path is not the HTML page", b"<html" not in b.lower(), str(s))

# project isolation / protected files / path safety -----------------------------------------------------------------
s, hd3, b = req("GET", "/api/projects", cookie=cookie); P = {p["name"]: p["id"] for p in json.loads(b)}
def files(pname, path): return req("GET", f"/api/projects/{P[pname]}/files?path={urllib.parse.quote(path)}", cookie=cookie)
for path in ("../py_shop/shop/cart.py", "../../etc/passwd", "/etc/passwd", "%2e%2e/%2e%2e/etc/passwd", "src/../../py_shop/shop/cart.py", ".env", "../.env"):
    s, _, b = files("js_app", path); rec(f"path '{path}' cannot read outside the project or a protected file", s >= 400 or b"root:" not in b and b"synthetic" not in b and b"class Cart" not in b, str(s))
s, _, b = files("py_shop", ""); tree = b.decode()
rec("protected .env is not listed in the project tree", ".env" not in tree and "synthetic-credential" not in tree)
s, _, b = req("GET", f"/api/projects/{P['py_shop']}/search?q=synthetic-credential&kind=content", cookie=cookie); rec("protected content is not searchable", b'"results": []' in b.replace(b'"results":[]', b'"results": []') or json.loads(b).get("results") == [])
s, _, b = files("py_shop", ".env"); rec("direct preview of .env refused", s >= 400 or b"synthetic" not in b, str(s))
leak = subprocess.run(["grep", "-rIl", "-e", MARKER, str(H)], capture_output=True, text=True).stdout.split()
rec("the protected marker appears nowhere in InterLLM's config, data, state or logs", not leak, f"{len(leak)} files")

# at-rest hygiene -----------------------------------------------------------------------------------------------------
def mode(p): return stat.S_IMODE(p.stat().st_mode)
rec("config, data and state directories are private (0700)", all(mode(H / d) == 0o700 for d in ("config", "data", "state")))
rec("approval key and channel key are 0600", mode(H / "config/approver/approval.key") == 0o600 and mode(H / "config/channel.key") == 0o600)
db = sqlite3.connect(f"file:{H}/data/state.db?mode=ro", uri=True)
rec("passwords are stored as salted scrypt hashes", db.execute("select pw_hash from users").fetchone()[0].startswith("scrypt$"))
rec("database file is private", mode(H / "data/state.db") & 0o077 == 0, oct(mode(H / "data/state.db")))
sess = db.execute("select created_at, expires_at from sessions order by created_at desc limit 1").fetchone(); rec("session lifetime is bounded (<= 8h)", sess and sess[1] - sess[0] <= 8 * 3600 + 5, f"{(sess[1]-sess[0])/3600:.1f} h" if sess else "")
rec("session tokens are stored hashed", all(len(r[0]) >= 32 and r[0] != cookie.split("=")[1] for r in db.execute("select id_hash from sessions")))

# model isolation ------------------------------------------------------------------------------------------------------
ps = subprocess.run(["ps", "-eo", "pid,args"], capture_output=True, text=True).stdout.splitlines()
bw = [l for l in ps if "bwrap" in l and str(H) in l]
rec("model runs under bubblewrap with --unshare-all (no network namespace shared)", bw and "--unshare-all" in bw[0], f"{len(bw)} sandbox process(es)")
llama = [int(re.match(r"\s*(\d+)", l).group(1)) for l in ps if "llama-server" in l and "bwrap" not in l and str(H) in l or ("llama-server" in l and "--models-dir" in l)]
if llama:
    llama = [max(llama)]; mynet = os.readlink("/proc/self/ns/net"); lnet = os.readlink(f"/proc/{llama[0]}/ns/net"); rec("model process has its own network namespace", mynet != lnet)
    mi = Path(f"/proc/{llama[0]}/mountinfo").read_text(); rec("model mount namespace exposes neither the approval key nor the config directory", "approver" not in mi and str(H / "config") not in mi)
    env = Path(f"/proc/{llama[0]}/environ").read_bytes().decode(errors="replace"); rec("model environment contains no credentials", not re.search(r"(PASSWORD|TOKEN|SECRET|KEY)=", env))
    rec("model has no TCP listener", not any(f"pid={llama[0]}," in l for l in ss.splitlines()))
else: rec("model process found", False)
print(f"{sum(r[1] for r in res)}/{len(res)} passed")
Path(os.environ.get("OUT", "sec.json")).write_text(json.dumps([{"name": n, "ok": o, "detail": d} for n, o, d in res], indent=1))

# logout revokes the session (last: it ends the session) --------------------------------------------------------
s, _, _ = req("POST", "/api/auth/logout", cookie=cookie, csrf=csrf); s2, _, _ = req("GET", "/api/projects", cookie=cookie)
print(("PASS " if (s == 200 and s2 == 401) else "FAIL ") + "logout revokes the session server-side", s, s2)

#!/usr/bin/env python3
"""Real-model benchmark against a RUNNING standard-mode InterLLM and a disposable project. Nothing is ever applied: every proposal is rejected.
Measures, per task: wall time, tokens, tokens/s, whether a reviewable change was produced, whether changed Python parses, whether existing definitions survived,
whether only the expected files changed. Also samples the RSS of the model server process.
  INTERLLM_URL=http://127.0.0.1:8100 BENCH_USER=.. BENCH_PASS=.. BENCH_PROJECT=shop python3 scripts/bench/model_bench.py [REPEATS] > results.json"""
import ast, json, os, re, sys, time, urllib.request, http.cookiejar

URL = os.environ.get("INTERLLM_URL", "http://127.0.0.1:8100"); REPEATS = int(sys.argv[1]) if len(sys.argv) > 1 else 3
cj = http.cookiejar.CookieJar(); op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj)); csrf = ""
def call(path, method="GET", body=None):
    req = urllib.request.Request(URL + "/api" + path, method=method, data=None if body is None else json.dumps(body).encode(), headers={"content-type": "application/json", "x-csrf-token": csrf})
    try:
        with op.open(req, timeout=60) as r: return r.status, json.loads(r.read() or b"null")
    except urllib.error.HTTPError as e: return e.code, None
st, j = call("/auth/login", "POST", {"username": os.environ["BENCH_USER"], "password": os.environ["BENCH_PASS"]}); csrf = j["csrf"]
pid = next(p["id"] for p in call("/projects")[1] if p["name"] == os.environ.get("BENCH_PROJECT", "shop"))

def rss_mib():
    best = 0
    for d in os.listdir("/proc"):
        if d.isdigit():
            try:
                if b"llama-server" in open(f"/proc/{d}/cmdline", "rb").read(): best = max(best, int(re.search(r"VmRSS:\s+(\d+)", open(f"/proc/{d}/status").read()).group(1)) // 1024)
            except (OSError, AttributeError): pass
    return best

SUITE = [
 ("readme", "Improve README.md: add a short 'Features' section listing what the Cart class does. Keep all existing text.", {"README.md"}, "docs", None),
 ("add_function", "In shop/cart.py add a method clear(self) to Cart that empties the cart. Do not change add or total.", {"shop/cart.py"}, "py", {"add", "total", "__init__"}),
 ("add_function_2", "In shop/cart.py add a method remove(self, name) to Cart that deletes an item by name. Do not change add or total.", {"shop/cart.py"}, "py", {"add", "total", "__init__"}),
 ("multi_file", "Add a method count(self) to Cart in shop/cart.py returning the number of distinct items, and mention it in README.md.", {"shop/cart.py", "README.md"}, "py", {"add", "total", "__init__"}),
 ("explain", "Explain how this repository works. Do not modify any files.", set(), "none", None),
]
out = []
for rep in range(REPEATS):
    for name, prompt, expect, kind, keep in SUITE:
        t0 = time.time(); st, t = call("/tasks", "POST", {"project_id": pid, "prompt": prompt}); tid = t["id"]; peak = 0
        while time.time() - t0 < 600:
            peak = max(peak, rss_mib()); s = call(f"/tasks/{tid}")[1]
            if s["state"] in ("AWAITING_APPROVAL", "COMPLETED", "FAILED", "BLOCKED", "CANCELLED", "TIMED_OUT"): break
            time.sleep(1)
        wall = time.time() - t0; rec = {"task": name, "repeat": rep + 1, "state": s["state"], "wall_s": round(wall, 1), "peak_model_rss_mib": peak,
            "prompt_tokens": s["stats"].get("prompt_tokens"), "completion_tokens": s["stats"].get("completion_tokens"), "tool_calls": s["stats"].get("tool_calls")}
        if s["stats"].get("completion_tokens") and wall: rec["completion_tok_per_s_wall"] = round(s["stats"]["completion_tokens"] / wall, 2)
        prop = call(f"/tasks/{tid}/proposal")[1] if s["state"] == "AWAITING_APPROVAL" else None
        files = {c["path"] for c in prop["changes"]} if prop else set()
        ok_files = files == expect and (bool(expect) or not files)
        parses = True; kept = True; dup = False
        if prop:
            for c in prop["changes"]:
                if c["path"].endswith(".py") and c["op"] != "delete":
                    try:
                        tree = ast.parse(c["content"])
                        allnames = [n.name for cl in tree.body if isinstance(cl, ast.ClassDef) for n in cl.body if isinstance(n, ast.FunctionDef)]
                        if len(allnames) != len(set(allnames)): dup = True          # the same method defined twice is NOT a success
                        if keep and c["path"] == "shop/cart.py": kept = keep <= set(allnames)
                    except SyntaxError: parses = False
        rec.update({"changed_files": sorted(files), "expected_files_exact": ok_files, "python_parses": parses, "existing_definitions_kept": kept, "duplicate_definitions": dup})
        rec["success"] = (s["state"] == "COMPLETED" and not expect) if kind == "none" else bool(prop and ok_files and parses and kept and not dup)
        if prop: call(f"/tasks/{tid}/reject", "POST", {"digest": prop["digest"]})
        out.append(rec); print(json.dumps(rec), file=sys.stderr)
n = len(out); ok = sum(r["success"] for r in out)
by = {}
for r in out: by.setdefault(r["task"], []).append(r["success"])
summary = {"runs": n, "successes": ok, "success_rate": round(ok / n, 3), "by_task": {k: f"{sum(v)}/{len(v)}" for k, v in by.items()},
           "median_wall_s": sorted(r["wall_s"] for r in out)[n // 2], "peak_model_rss_mib": max(r["peak_model_rss_mib"] for r in out)}
print(json.dumps({"summary": summary, "runs": out}, indent=1))

#!/usr/bin/env python3
"""Run an evaluation task set against a RUNNING standard-mode InterLLM and grade it with eval_checks.py. Nothing is ever applied: every proposal is rejected.
  INTERLLM_URL=http://127.0.0.1:8100 BENCH_USER=.. BENCH_PASS=.. python3 scripts/bench/eval_runner.py eval/dev_tasks.json [--repeats N] [--only d01,d02] > results.json
Each task's fixture must already be registered as a project named after the fixture directory (see eval/README.md)."""
import http.cookiejar, importlib.util, json, os, re, statistics, sys, time, urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("eval_checks", ROOT / "scripts/bench/eval_checks.py"); EC = importlib.util.module_from_spec(spec); spec.loader.exec_module(EC)
URL = os.environ.get("INTERLLM_URL", "http://127.0.0.1:8100")
args = sys.argv[1:]; tasks_file = args[0]; repeats = int(args[args.index("--repeats") + 1]) if "--repeats" in args else 1
only = set(args[args.index("--only") + 1].split(",")) if "--only" in args else None
cj = http.cookiejar.CookieJar(); op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj)); csrf = ""


def call(path, method="GET", body=None):
    req = urllib.request.Request(URL + "/api" + path, method=method, data=None if body is None else json.dumps(body).encode(), headers={"content-type": "application/json", "x-csrf-token": csrf})
    try:
        with op.open(req, timeout=60) as r: return r.status, json.loads(r.read() or b"null")
    except urllib.error.HTTPError as e: return e.code, None


def rss_mib():
    best = 0
    for d in os.listdir("/proc"):
        if d.isdigit():
            try:
                if b"llama-server" in open(f"/proc/{d}/cmdline", "rb").read(): best = max(best, int(re.search(r"VmRSS:\s+(\d+)", open(f"/proc/{d}/status").read()).group(1)) // 1024)
            except (OSError, AttributeError): pass
    return best


st, j = call("/auth/login", "POST", {"username": os.environ["BENCH_USER"], "password": os.environ["BENCH_PASS"]}); csrf = j["csrf"]
projects = {p["name"]: p["id"] for p in call("/projects")[1]}
for pair in filter(None, os.environ.get("EVAL_PROJECT_MAP", "").split(",")):        # FIXTURE=PROJECT_NAME when a project had to be registered under another name
    fx, _, name = pair.partition("="); projects[fx] = projects[name]
data = json.load(open(tasks_file)); out = []
for rep in range(repeats):
    for t in data["tasks"]:
        if only and t["id"] not in only: continue
        pid = projects[t["fixture"]]; t0 = time.time(); tid = call("/tasks", "POST", {"project_id": pid, "prompt": t["prompt"]})[1]["id"]; peak = 0
        while time.time() - t0 < 600:
            peak = max(peak, rss_mib()); s = call(f"/tasks/{tid}")[1]
            if s["state"] in ("AWAITING_APPROVAL", "COMPLETED", "FAILED", "BLOCKED", "CANCELLED", "TIMED_OUT"): break
            time.sleep(1)
        wall = time.time() - t0
        prop = call(f"/tasks/{tid}/proposal")[1] if s["state"] == "AWAITING_APPROVAL" else None
        rep_text = ""
        if s["state"] in ("COMPLETED", "AWAITING_APPROVAL", "FAILED"):
            r = call(f"/tasks/{tid}/report")[1] or {}; rep_text = json.dumps(r.get("report", r))
        ok, why = EC.grade(t, ROOT / "eval/fixtures" / t["fixture"], (prop or {}).get("changes", []), s["state"], rep_text)
        rec = {"id": t["id"], "category": t["category"], "repeat": rep + 1, "state": s["state"], "success": ok, "reasons": why, "wall_s": round(wall, 1), "peak_model_rss_mib": peak,
               "prompt_tokens": s["stats"].get("prompt_tokens"), "completion_tokens": s["stats"].get("completion_tokens"), "tool_calls": s["stats"].get("tool_calls"), "task_id": tid}
        if prop: call(f"/tasks/{tid}/reject", "POST", {"digest": prop["digest"]})
        out.append(rec); print(json.dumps(rec), file=sys.stderr)
by = {}
for r in out: by.setdefault(r["category"], []).append(r["success"])
n = len(out)
print(json.dumps({"summary": {"set": data["name"], "runs": n, "successes": sum(r["success"] for r in out), "success_rate": round(sum(r["success"] for r in out) / n, 3),
                              "by_category": {k: f"{sum(v)}/{len(v)}" for k, v in by.items()}, "median_wall_s": statistics.median(r["wall_s"] for r in out), "peak_model_rss_mib": max(r["peak_model_rss_mib"] for r in out)}, "runs": out}, indent=1))

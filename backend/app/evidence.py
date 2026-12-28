"""Deterministic test/build evidence. Nothing here is model-written: verification claims in a report come from this module only.

Status vocabulary (never conflated): PASSED, FAILED, SKIPPED_NO_TESTS, UNAVAILABLE (sandbox blocked/unqualified), NOT_RUN, STALE (code changed after the
run) and, for compile-only checks, SYNTAX_ONLY. A syntax check is never reported as a build or as tests."""
from __future__ import annotations

import re

FAIL_HDR = re.compile(r"^(FAIL|ERROR): (\S+) \(([^)]+)\)", re.M)
RAN = re.compile(r"^Ran (\d+) tests? in", re.M)
OUTCOME = re.compile(r"^(OK|FAILED)(?: \(([^)]*)\))?", re.M)
TB_FILE = re.compile(r'File "([^"]+)", line (\d+)')
ASSERT = re.compile(r"^(AssertionError|[A-Za-z]*Error|[A-Za-z]*Exception)(?:: (.*))?$", re.M)
BUILD_RE = re.compile(r"^BUILD-RESULT (\{.*\})$", re.M)


def analyze_unittest(output: str) -> dict:
    """Structured facts from a unittest -v transcript: counts, failing tests with file:line and the final exception line."""
    out = {"ran": None, "outcome": None, "failures": []}
    m = RAN.search(output or ""); out["ran"] = int(m.group(1)) if m else None
    o = OUTCOME.findall(output or ""); out["outcome"] = o[-1][0] if o else None
    parts = FAIL_HDR.split(output or "")           # [pre, kind, name, cls, body, kind, name, cls, body...]
    for i in range(1, len(parts) - 3, 4):
        kind, name, cls, body = parts[i], parts[i + 1], parts[i + 2], parts[i + 3]
        body = body.split("\n======", 1)[0]
        frames = [(f, int(n)) for f, n in TB_FILE.findall(body) if not f.startswith(("/usr/", "/work/.", "<")) and "unittest" not in f]
        last = [l for l in body.splitlines() if ASSERT.match(l.strip())][-1:]
        out["failures"].append({"kind": kind, "test": f"{cls}.{name}", "where": [f"{f.removeprefix('/work/')}:{n}" for f, n in frames[-2:]], "message": (last[0].strip() if last else "")[:240]})
        if len(out["failures"]) >= 8: break
    if out["outcome"] == "FAILED" and not out["failures"]:       # import errors, collection failures, etc.
        errs = [l for l in (output or "").splitlines() if ASSERT.match(l.strip())][-1:]
        out["failures"].append({"kind": "ERROR", "test": "(collection/import)", "where": [], "message": (errs[0].strip() if errs else "see output")[:240]})
    return out


def failure_brief(rec: dict, attempts_left: int) -> str:
    """Compact, grounded observation appended after a failed run so the model can correct the SOURCE (not the tests)."""
    if rec["template"] == "python_unittest":
        a = analyze_unittest(rec.get("output", "")); lines = [f"TEST RUN FAILED: ran={a['ran']} outcome={a['outcome']}"]
        for f in a["failures"][:5]: lines.append(f"- {f['kind']} {f['test']} at {', '.join(f['where']) or '?'}: {f['message']}")
    elif rec["template"] == "python_build":
        b = BUILD_RE.search(rec.get("output", "")); lines = ["BUILD FAILED"]
        if b:
            import json
            try:
                d = json.loads(b.group(1)); lines += [f"- import {m}: {e.splitlines()[-1] if e else 'failed'}" for m, ok, e in d["imports"] if not ok][:5]
                if not d["compile"]: lines.append("- byte-compilation failed (syntax error)")
            except ValueError: pass
    else: lines = [f"COMMAND {rec['template']} FAILED (exit {rec['exit_code']})"]
    lines.append(f"Correction attempts left: {attempts_left}. Fix the production code; do NOT edit, weaken or delete existing tests. Then re-run.")
    return "\n".join(lines)


def _label(rec, write_seq, digest=None, *, kind: str = "unittest"):
    """One run -> one label. A run counts as PASSED only if EVERYTHING that makes it evidence is present and intact."""
    if rec is None: return "NOT_RUN"
    st = rec["status"]
    if st in ("BLOCKED", "DEFERRED", "BUSY", "ERROR"): return "UNAVAILABLE"
    if rec.get("write_seq") != write_seq or (digest is not None and rec.get("tree_digest") != digest): return "STALE"      # bound to the exact tree, not only a counter
    if st in ("FAILED", "TIMEOUT", "TIMED_OUT"): return "FAILED"
    if st != "OK": return "UNAVAILABLE"
    if rec.get("truncated"): return "TRUNCATED"                                  # a cut-off transcript cannot prove success
    if rec.get("cleanup", "n/a") != "verified": return "UNVERIFIED_CLEANUP"       # the sandbox could not prove the container was removed
    out = rec.get("output", "")
    if kind == "unittest":
        a = analyze_unittest(out)
        if a["ran"] is None or a["outcome"] != "OK": return "EVIDENCE_MISSING"
        if a["ran"] == 0: return "NO_TESTS_RAN"                                    # zero discovered tests is not a pass
    if kind == "build" and not BUILD_RE.search(out): return "EVIDENCE_MISSING"
    return "PASSED"


def summarize(results: list[dict], write_seq: int, *, sandbox_ok: bool, has_tests: bool, changed: bool, tree_digest: str | None = None) -> dict:
    """The authoritative verification summary for a task. `results` are ctx.exec_results (tagged with write_seq and tree_digest at run time).
    Only a FULL-suite run (no target) counts for `tests`; a targeted run is reported separately and never replaces it."""
    last = {}; full = {}; targeted = None
    for r in results:
        last[r["template"]] = r
        if r["template"] == "python_unittest":
            if r.get("target"): targeted = r
            else: full[r["template"]] = r
    t = full.get("python_unittest"); b = last.get("python_build"); c = last.get("python_compile")
    if t is None and not sandbox_ok: tests = "UNAVAILABLE"
    elif t is None and not has_tests: tests = "SKIPPED_NO_TESTS"
    else: tests = _label(t, write_seq, tree_digest, kind="unittest")
    if tests == "NO_TESTS_RAN" and not has_tests: tests = "SKIPPED_NO_TESTS"          # nothing exists to run: honest skip, not a pass
    build = "UNAVAILABLE" if not sandbox_ok and b is None else _label(b, write_seq, tree_digest, kind="build")
    bd = None
    if b and build in ("PASSED", "FAILED", "STALE"):
        m = BUILD_RE.search(b.get("output", ""))
        if m:
            import json
            try: bd = json.loads(m.group(1))
            except ValueError: build = "EVIDENCE_MISSING" if build == "PASSED" else build
    if build == "PASSED" and bd is not None:
        if str(bd.get("backend", "")).startswith("UNAVAILABLE"): build = "PACKAGING_ONLY"        # packaged and import-checked, but the DECLARED backend was never built
        elif not bd.get("compile") or not all(i[1] for i in bd.get("imports", [])) or not bd.get("package"): build = "FAILED"
    syntax = "SYNTAX_ONLY:" + _label(c, write_seq, tree_digest, kind="compile") if c else "NOT_RUN"
    ev = {"tests": tests, "build": build, "compile_check": syntax, "sandbox_verified": bool(sandbox_ok), "changed": changed,
          "targeted_tests": _label(targeted, write_seq, tree_digest, kind="unittest") if targeted else "NOT_RUN",
          "runs": [{"template": r["template"], "target": r.get("target"), "status": r["status"], "current": r.get("write_seq") == write_seq and (tree_digest is None or r.get("tree_digest") == tree_digest)} for r in results]}
    if t and tests in ("PASSED", "FAILED", "STALE"): a = analyze_unittest(t.get("output", "")); ev["tests_detail"] = {"ran": a["ran"], "failures": a["failures"][:5]}
    if bd is not None and build in ("PASSED", "FAILED", "STALE", "PACKAGING_ONLY"):
        try: ev["build_detail"] = {"compile": bd["compile"], "imports_ok": sum(1 for i in bd["imports"] if i[1]), "imports_total": len(bd["imports"]), "package": bd["package"], "backend": bd["backend"]}
        except (KeyError, TypeError): ev["build"] = build = "EVIDENCE_MISSING"
    ev["verified"] = bool(sandbox_ok and tests in ("PASSED", "SKIPPED_NO_TESTS") and build == "PASSED")
    return ev


def render(ev: dict) -> str:
    L = ["VERIFICATION (computed by the platform from sandbox results, not written by the model):"]
    L.append(f"- project execution: {'enabled (experimental configuration)' if ev['sandbox_verified'] else 'disabled in this release - tests and builds were not run'}")
    td = ev.get("tests_detail"); L.append(f"- tests: {'not run' if ev['tests'] == 'UNAVAILABLE' else ev['tests']}" + (f" ({td['ran']} run, {len(td['failures'])} failing)" if td and td["ran"] is not None else ""))
    bd = ev.get("build_detail"); L.append(f"- build: {'not run' if ev['build'] == 'UNAVAILABLE' else ev['build']}" + (f" (compile={'ok' if bd['compile'] else 'FAILED'}, imports {bd['imports_ok']}/{bd['imports_total']}, package={bd['package']}, backend: {bd['backend']})" if bd else ""))
    if ev.get("targeted_tests", "NOT_RUN") != "NOT_RUN": L.append(f"- targeted test run: {ev['targeted_tests']} (does NOT replace the full suite)")
    if ev["build"] == "PACKAGING_ONLY": L.append("- note: the project declares a build backend that is not available offline; only compile, import and packaging checks ran. The declared build was NOT performed.")
    if ev["tests"] in ("TRUNCATED", "UNVERIFIED_CLEANUP", "EVIDENCE_MISSING", "NO_TESTS_RAN") or ev["build"] in ("TRUNCATED", "UNVERIFIED_CLEANUP", "EVIDENCE_MISSING"): L.append("- note: a run exists but its evidence is incomplete (truncated, unverified cleanup, or missing result lines); it is not counted as a pass.")
    if ev["compile_check"] != "NOT_RUN": L.append(f"- compile-only check: {ev['compile_check']} (syntax only, not a build)")
    if ev["changed"] and not ev["verified"]: L.append("- RESULT: changes are NOT fully verified; review the diff manually.")
    elif ev["changed"]: L.append("- RESULT: tests and build passed on the final code.")
    return "\n".join(L)

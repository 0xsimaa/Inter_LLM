"""Evidence, failure analysis, stale-result invalidation, protected tests, bounded corrections, genuine build parsing."""
import json, pytest
from types import SimpleNamespace
from app import evidence as E
from app.safefs import PathError
from app import tools as T
from app.config import Limits

UT_FAIL = """test_ok (test_calc.T.test_ok) ... ok
test_div (test_calc.T.test_div) ... FAIL

======================================================================
FAIL: test_div (test_calc.T.test_div)
----------------------------------------------------------------------
Traceback (most recent call last):
  File "/work/test_calc.py", line 9, in test_div
    self.assertEqual(div(1, 0), None)
  File "/work/calc.py", line 4, in div
    return a / b
ZeroDivisionError: division by zero

----------------------------------------------------------------------
Ran 2 tests in 0.002s

FAILED (failures=1)
"""
UT_OK = "test_ok (test_calc.T.test_ok) ... ok\n\n----------------------------------------------------------------------\nRan 1 test in 0.001s\n\nOK\n"
BUILD_OK = 'BUILD-RESULT {"compile":true,"imports":[["calc",true,""]],"package":{"files":3,"bytes":900,"sha256":"abcd"},"backend":"none declared"}'
BUILD_BAD = 'BUILD-RESULT {"compile":true,"imports":[["calc",false,"Traceback...\\nModuleNotFoundError: No module named \'zzz\'"]],"package":{"files":1,"bytes":10,"sha256":"ab"},"backend":"none declared"}'


def rec(tpl, status, out, seq=0, **kw): return {"template": tpl, "status": status, "exit_code": 0 if status == "OK" else 1, "output": out, "write_seq": seq, "truncated": False, "cleanup": "verified", "target": None, "tree_digest": "D", **kw}


def test_unittest_failure_analysis_is_structured():
    a = E.analyze_unittest(UT_FAIL); assert a["ran"] == 2 and a["outcome"] == "FAILED" and len(a["failures"]) == 1
    f = a["failures"][0]; assert f["test"] == "T.test_div" or "test_div" in f["test"]; assert any("calc.py:4" in w for w in f["where"]) and "ZeroDivisionError" in f["message"]
    brief = E.failure_brief(rec("python_unittest", "FAILED", UT_FAIL), 2); assert "calc.py:4" in brief and "do NOT edit" in brief and "attempts left: 2" in brief


def test_import_error_collection_failure_still_reported():
    a = E.analyze_unittest("ImportError: Failed to import test module: test_x\nTraceback...\nModuleNotFoundError: No module named 'q'\n\nRan 1 test in 0.0s\n\nFAILED (errors=1)\n")
    assert a["outcome"] == "FAILED" and a["failures"] and "ModuleNotFoundError" in a["failures"][0]["message"]


def test_evidence_vocabulary_never_conflates():
    ok = E.summarize([rec("python_unittest", "OK", UT_OK, 2), rec("python_build", "OK", BUILD_OK, 2)], 2, sandbox_ok=True, has_tests=True, changed=True)
    assert ok["tests"] == "PASSED" and ok["build"] == "PASSED" and ok["verified"] is True
    stale = E.summarize([rec("python_unittest", "OK", UT_OK, 1), rec("python_build", "OK", BUILD_OK, 1)], 2, sandbox_ok=True, has_tests=True, changed=True)
    assert stale["tests"] == "STALE" and stale["build"] == "STALE" and stale["verified"] is False                      # code changed after the run
    blocked = E.summarize([rec("python_unittest", "BLOCKED", "", 0)], 1, sandbox_ok=False, has_tests=True, changed=True)
    assert blocked["tests"] == "UNAVAILABLE" and blocked["build"] == "UNAVAILABLE" and blocked["verified"] is False
    assert E.summarize([], 0, sandbox_ok=True, has_tests=False, changed=True)["tests"] == "SKIPPED_NO_TESTS"
    syn = E.summarize([rec("python_compile", "OK", "", 1)], 1, sandbox_ok=True, has_tests=False, changed=True)
    assert syn["compile_check"].startswith("SYNTAX_ONLY") and syn["build"] == "NOT_RUN" and syn["verified"] is False      # a compile check is never a build
    bad = E.summarize([rec("python_unittest", "OK", UT_OK, 1), rec("python_build", "FAILED", BUILD_BAD, 1)], 1, sandbox_ok=True, has_tests=True, changed=True)
    assert bad["build"] == "FAILED" and bad["build_detail"]["imports_ok"] == 0 and not bad["verified"]
    txt = E.render(bad); assert "FAILED" in txt and "NOT fully verified" in txt and "computed by the platform" in txt


def ctx(tmp_path, **kw):
    ws = tmp_path / "ws"; ws.mkdir(); (ws / "calc.py").write_text("def div(a, b):\n    return a / b\n"); (ws / "test_calc.py").write_text("import unittest\n")
    c = T.ToolContext("0123456789abcdef", ws, tmp_path / "snap", {"calc.py": {}, "test_calc.py": {}}, Limits(), None, **kw); return c


def test_existing_tests_cannot_be_edited_or_deleted_but_new_ones_can(tmp_path):
    c = ctx(tmp_path)
    with pytest.raises(PathError, match="existing test"): T.t_modify(c, T.ModifyFile(path="test_calc.py", content="pass\n"))
    with pytest.raises(PathError, match="existing test"): T.t_delete(c, T.DeleteFile(path="test_calc.py"))
    T.t_create(c, T.CreateFile(path="tests/test_new.py", content="import unittest\n")); assert c.write_seq == 1
    T.t_modify(c, T.ModifyFile(path="calc.py", old_text="a / b", new_text="a / b if b else None")); assert c.write_seq == 2


def test_corrections_are_bounded(tmp_path):
    c = ctx(tmp_path); c.max_corrections = 2
    for i in range(2):
        c.last_failed = True; T.t_modify(c, T.ModifyFile(path="calc.py", content=f"x = {i}\n"))
    c.last_failed = True
    with pytest.raises(PathError, match="correction budget exhausted"): T.t_modify(c, T.ModifyFile(path="calc.py", content="x = 9\n"))
    assert (c.workspace / "calc.py").read_text() == "x = 1\n" and c.corrections == 3


def test_every_mutation_invalidates_earlier_results(tmp_path):
    c = ctx(tmp_path); c.exec_results.append(rec("python_unittest", "OK", UT_OK, c.write_seq))
    assert E.summarize(c.exec_results, c.write_seq, sandbox_ok=True, has_tests=True, changed=False)["tests"] == "PASSED"
    T.t_modify(c, T.ModifyFile(path="calc.py", content="y = 2\n"))
    assert E.summarize(c.exec_results, c.write_seq, sandbox_ok=True, has_tests=True, changed=True)["tests"] == "STALE"


def test_build_tool_parses_structured_result(tmp_path):
    class R:
        def run(self, tpl, ws, target, task_id, exclude=frozenset()): return SimpleNamespace(status="FAILED", exit_code=1, detail="", truncated=False, duration_s=0.1, output="noise\n" + BUILD_BAD + "\n", cleanup="verified", shortfall_mib=0)
    c = ctx(tmp_path); c.runner = R(); rec_ = T.t_build(c, None)
    assert rec_["template"] == "python_build" and rec_["build"]["imports"][0]["ok"] is False and rec_["build"]["package"]["files"] == 1 and c.last_failed


def test_build_driver_really_builds_and_catches_breakage(tmp_path):
    """Run the actual BUILD_DRIVER on the host interpreter against disposable projects (no sandbox claim: this tests the driver logic only)."""
    import subprocess, sys, re
    from runner.executor import BUILD_DRIVER
    drv = BUILD_DRIVER.replace("/work/.out", str(tmp_path / "out"))
    def go(files):
        d = tmp_path / ("p%d" % len(list(tmp_path.glob("p*")))); d.mkdir()
        for k, v in files.items(): (d / k).parent.mkdir(parents=True, exist_ok=True); (d / k).write_text(v)
        r = subprocess.run([sys.executable, "-B", "-c", drv], cwd=d, capture_output=True, text=True, timeout=60); m = re.search(r"^BUILD-RESULT (\{.*\})$", r.stdout, re.M)
        return r.returncode, json.loads(m.group(1))
    rc, b = go({"pkg/__init__.py": "x = 1\n", "app.py": "import pkg\n", "README.md": "hi\n"}); assert rc == 0 and b["compile"] and all(i[1] for i in b["imports"]) and b["package"]["files"] == 3
    rc2, b2 = go({"pkg/__init__.py": "import definitely_missing_xyz\n"}); assert rc2 == 1 and not b2["imports"][0][1] and "definitely_missing_xyz" in b2["imports"][0][2]
    rc3, b3 = go({"a.py": "x = (\n"}); assert rc3 == 1 and b3["compile"] is False
    rc4, b4 = go({"a.py": "x = 1\n", "pyproject.toml": "[build-system]\nrequires=['setuptools']\n"}); assert rc4 == 0 and b4["backend"].startswith("UNAVAILABLE")      # never pretend a backend ran
    h1 = go({"a.py": "x = 1\n"})[1]["package"]["sha256"]; h2 = go({"a.py": "x = 1\n"})[1]["package"]["sha256"]; assert h1 == h2                                  # deterministic package


# ================================================================== revision 5: what may count as verification
S = lambda rs, **kw: E.summarize(rs, 2, sandbox_ok=True, has_tests=kw.pop("has_tests", True), changed=True, tree_digest=kw.pop("tree_digest", "D"))
GOOD = lambda **kw: [rec("python_unittest", "OK", UT_OK, 2, **kw), rec("python_build", "OK", BUILD_OK, 2, **kw)]
UT_ZERO = "\n----------------------------------------------------------------------\nRan 0 tests in 0.000s\n\nNO TESTS RAN\n"
BUILD_PKG = 'BUILD-RESULT {"compile":true,"imports":[["calc",true,""]],"package":{"files":3,"bytes":900,"sha256":"abcd"},"backend":"UNAVAILABLE: pyproject declares a build backend that is not present in the offline sandbox image"}'


def test_baseline_good_run_is_verified():
    ev = S(GOOD()); assert ev["tests"] == "PASSED" and ev["build"] == "PASSED" and ev["verified"] is True


def test_a_targeted_test_run_never_replaces_the_full_suite():
    rs = [rec("python_unittest", "OK", UT_OK, 2, target="tests/unit"), rec("python_build", "OK", BUILD_OK, 2)]
    ev = S(rs); assert ev["tests"] == "NOT_RUN" and ev["targeted_tests"] == "PASSED" and ev["verified"] is False                 # only the targeted run exists
    ev = S([*rs, rec("python_unittest", "OK", UT_OK, 2)]); assert ev["tests"] == "PASSED" and ev["verified"] is True              # a full run after it does count
    ev = S([rec("python_unittest", "FAILED", UT_FAIL, 2), rec("python_unittest", "OK", UT_OK, 2, target="tests/unit"), rec("python_build", "OK", BUILD_OK, 2)])
    assert ev["tests"] == "FAILED" and ev["verified"] is False                                                                       # a passing targeted run cannot mask a failing full suite


def test_zero_discovered_tests_is_not_a_pass():
    assert S([rec("python_unittest", "OK", UT_ZERO, 2), rec("python_build", "OK", BUILD_OK, 2)])["tests"] == "EVIDENCE_MISSING"      # no 'OK' outcome line
    z = "\nRan 0 tests in 0.000s\n\nOK\n"
    ev = S([rec("python_unittest", "OK", z, 2), rec("python_build", "OK", BUILD_OK, 2)]); assert ev["tests"] == "NO_TESTS_RAN" and ev["verified"] is False
    ev = S([rec("python_unittest", "OK", z, 2), rec("python_build", "OK", BUILD_OK, 2)], has_tests=False); assert ev["tests"] == "SKIPPED_NO_TESTS" and ev["verified"] is True   # nothing to run: honest skip


@pytest.mark.parametrize("over,label", [({"truncated": True}, "TRUNCATED"), ({"cleanup": "failed"}, "UNVERIFIED_CLEANUP"), ({"cleanup": "n/a"}, "UNVERIFIED_CLEANUP"), ({"tree_digest": "OTHER"}, "STALE")])
def test_incomplete_or_unbound_evidence_is_not_verification(over, label):
    ev = S(GOOD(**over)); assert ev["tests"] == label and ev["build"] == label and ev["verified"] is False


def test_missing_result_lines_are_not_a_pass():
    ev = S([rec("python_unittest", "OK", "some noise\n", 2), rec("python_build", "OK", "no marker\n", 2)]); assert ev["tests"] == "EVIDENCE_MISSING" and ev["build"] == "EVIDENCE_MISSING" and not ev["verified"]
    ev = S([rec("python_unittest", "OK", UT_OK, 2), rec("python_build", "OK", "BUILD-RESULT {broken", 2)]); assert ev["build"] == "EVIDENCE_MISSING" and not ev["verified"]


def test_declared_build_backend_unavailable_is_packaging_only_not_a_build():
    ev = S([rec("python_unittest", "OK", UT_OK, 2), rec("python_build", "OK", BUILD_PKG, 2)])
    assert ev["build"] == "PACKAGING_ONLY" and ev["verified"] is False and "NOT performed" in E.render(ev)
    assert ev["build_detail"]["backend"].startswith("UNAVAILABLE")


def test_a_failed_build_stage_inside_an_ok_exit_is_failed():
    bad = BUILD_OK.replace('"compile":true', '"compile":false'); ev = S([rec("python_unittest", "OK", UT_OK, 2), rec("python_build", "OK", bad, 2)]); assert ev["build"] == "FAILED" and not ev["verified"]


def test_runner_receives_the_exact_proposed_tree_without_deletions(tmp_path):
    from app.runner_client import scan_files, tree_digest
    ws = tmp_path / "ws"; ws.mkdir(); (ws / "keep.py").write_text("x = 1\n"); (ws / "gone.py").write_text("y = 2\n"); (ws / "sub").mkdir(); (ws / "sub" / "gone2.py").write_text("z\n")
    names = lambda ex: sorted(f[0] for f in scan_files(ws, ex))
    assert names(frozenset()) == ["gone.py", "keep.py", "sub/gone2.py"] and names(frozenset({"gone.py", "sub/gone2.py"})) == ["keep.py"]
    d_all = tree_digest(ws); d_x = tree_digest(ws, frozenset({"gone.py"})); assert d_all != d_x and d_x == tree_digest(ws, frozenset({"gone.py"}))
    (ws / "keep.py").write_text("x = 2\n"); assert tree_digest(ws, frozenset({"gone.py"})) != d_x                      # content change -> new digest


def test_exec_tool_sends_exclusions_and_binds_digest(tmp_path):
    seen = {}
    class R:
        def run(self, tpl, ws, target, task_id, exclude=frozenset()):
            seen["exclude"] = set(exclude); return SimpleNamespace(status="OK", exit_code=0, detail="", truncated=False, duration_s=0.1, output=UT_OK, cleanup="verified", shortfall_mib=0)
    ws = tmp_path / "ws"; ws.mkdir(); (ws / "calc.py").write_text("x=1\n"); (ws / "old.py").write_text("y\n")
    c = T.ToolContext("0123456789abcdef", ws, tmp_path / "snap", {"calc.py": {}, "old.py": {}}, Limits(), R())
    T.t_delete(c, T.DeleteFile(path="old.py")); rec_ = T._exec(c, "python_unittest", None)
    from app.runner_client import tree_digest
    assert seen["exclude"] == {"old.py"} and rec_["tree_digest"] == tree_digest(ws, frozenset({"old.py"})) != tree_digest(ws)
    ev = E.summarize(c.exec_results, c.write_seq, sandbox_ok=True, has_tests=True, changed=True, tree_digest=tree_digest(ws, frozenset({"old.py"}))); assert ev["tests"] == "PASSED"
    ev = E.summarize(c.exec_results, c.write_seq, sandbox_ok=True, has_tests=True, changed=True, tree_digest=tree_digest(ws)); assert ev["tests"] == "STALE"    # evidence for a different tree

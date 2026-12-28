"""Tool registry and authorization gateway. Model output is untrusted input:
every call is schema-validated, policy-checked and audited by this module."""
from __future__ import annotations

import json
import os
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from . import snapshots
from .config import Limits
from .safefs import PathError, SKIP_DIRS, SECRET_NAMES, clean_rel, read_text, resolve_in, write_text
from .runner_client import RunnerClient, runner_task_id, tree_digest
from runner import admission


class Args(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=False)

    @model_validator(mode="before")
    @classmethod
    def _drop_blank_unknown(cls, v):
        # A blank value for a field this tool does not have carries no information (small models pad calls with unused empty fields); anything non-blank is still rejected.
        if isinstance(v, dict):
            known = set(cls.model_fields)
            return {k: x for k, x in v.items() if k in known or x not in ("", None)}
        return v


class NoArgs(Args): pass
class ListFiles(Args): path: str = "."; max_entries: int = Field(100, ge=1, le=300)
class ReadFile(Args): path: str; start_line: int = Field(1, ge=1); max_lines: int = Field(200, ge=1, le=400)
class SearchFiles(Args): query: str = Field(min_length=1, max_length=100); path: str = "."; max_results: int = Field(30, ge=1, le=100)
class CreateFile(Args): path: str; content: str = Field(max_length=262144)
class ModifyFile(Args):
    @model_validator(mode="before")
    @classmethod
    def _drop_blank_alternatives(cls, v):
        # Small models often send the unused alternative as an empty string; that is unambiguous, so it is read as "absent".
        if isinstance(v, dict) and v.get("content") not in (None, ""):
            v = {k: x for k, x in v.items() if not (k in ("old_text", "new_text") and x in ("", None))}
        elif isinstance(v, dict) and v.get("old_text") not in (None, ""):
            v = {k: x for k, x in v.items() if not (k == "content" and x in ("", None))}
        return v
    path: str
    content: str | None = Field(None, max_length=262144)
    old_text: str | None = Field(None, max_length=20000)
    new_text: str | None = Field(None, max_length=60000)
class InsertLines(Args): path: str; after_line: int = Field(ge=0, le=100000); text: str = Field(min_length=1, max_length=60000)
class ReplaceLines(Args): path: str; start_line: int = Field(ge=1, le=100000); end_line: int = Field(ge=1, le=100000); text: str = Field(min_length=1, max_length=60000)
class DeleteFile(Args): path: str
class ExecCmd(Args): template: Literal["python_unittest", "python_compile", "python_build"]; target: str | None = None
class RunTests(Args): framework: Literal["auto", "unittest"] = "auto"; target: str | None = None
class RunBuild(Args): pass
class FindSymbol(Args): name: str = Field(min_length=1, max_length=80, pattern=r"^[A-Za-z_$][\w$]*$"); max_results: int = Field(20, ge=1, le=50)
class StructureArgs(Args): max_depth: int = Field(3, ge=1, le=6)
class RenameFile(Args): path: str; new_path: str
class ValidateSyntax(Args): path: str
class Report(Args): summary: str = Field(min_length=1, max_length=6000); status: Literal["complete", "incomplete"] = "complete"


@dataclass
class ToolContext:
    task_id: str
    workspace: Path
    snapshot: Path
    manifest: dict
    limits: Limits
    runner: RunnerClient
    deletions: list[str] = field(default_factory=list)
    exec_results: list[dict] = field(default_factory=list)
    written_bytes: int = 0
    write_seq: int = 0            # bumped by every workspace mutation; results with an older seq are STALE
    corrections: int = 0          # writes made after a failed run (bounded correction attempts)
    max_corrections: int = 3
    last_failed: bool = False
    touched: set = field(default_factory=set)
    report: dict | None = None
    cancelled: Callable[[], bool] = lambda: False
    model: Any = None            # for memory-pressure eviction (optional)
    evict_gain_mib: int = 0
    sleep: Callable[[float], None] = time.sleep
    additive: bool = False


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    schema: type[Args]
    kind: str            # read | write | exec | meta
    timeout_s: int
    handler: Callable[[ToolContext, Any], Any]
    max_output: int = 6000


def _tech(ws: Path) -> list[str]:
    t = []
    names = {p.name for p in ws.iterdir()} if ws.exists() else set()
    if names & {"pyproject.toml", "setup.py", "requirements.txt", "setup.cfg"} or any(ws.glob("*.py")): t.append("python")
    if "package.json" in names: t.append("node")
    if "tsconfig.json" in names: t.append("typescript")
    if "go.mod" in names: t.append("go")
    if "Cargo.toml" in names: t.append("rust")
    if "Dockerfile" in names: t.append("docker")
    return t


def detect_technologies(root: Path) -> list[str]:
    try: return _tech(root)
    except OSError: return []


def _walk(ws: Path, rel: str):
    base = resolve_in(ws, rel, must_exist=True) if rel not in (".", "") else ws
    if not base.is_dir(): raise PathError("not a directory")
    for dp, dirs, files in os.walk(base, followlinks=False):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS and not os.path.islink(os.path.join(dp, d))
                         and not SECRET_NAMES.search(os.path.relpath(os.path.join(dp, d), ws).replace(os.sep, "/") + "/"))
        for f in sorted(files):
            p = Path(dp) / f; rel = os.path.relpath(p, ws).replace(os.sep, "/")
            if p.is_symlink() or SECRET_NAMES.search(rel): continue
            yield rel, p


def t_inspect(ctx, a):
    files = [r for r, _ in _walk(ctx.workspace, ".")]
    exts: dict[str, int] = {}
    for f in files: exts[os.path.splitext(f)[1] or "(none)"] = exts.get(os.path.splitext(f)[1] or "(none)", 0) + 1
    top = sorted({f.split("/")[0] for f in files})[:60]
    return {"technologies": _tech(ctx.workspace), "file_count": len(files), "extensions": dict(sorted(exts.items(), key=lambda x: -x[1])[:12]),
            "top_level": top, "tests_present": [f for f in files if "test" in f.lower()][:15]}


def t_list(ctx, a: ListFiles):
    out = [r for r, _ in _walk(ctx.workspace, a.path)]
    return {"files": out[: a.max_entries], "total": len(out)}


def t_read(ctx, a: ReadFile):
    p = resolve_in(ctx.workspace, a.path, must_exist=True)
    text = read_text(p, 400_000)
    lines = text.splitlines()
    sel = lines[a.start_line - 1: a.start_line - 1 + a.max_lines]
    return {"path": clean_rel(a.path), "start_line": a.start_line, "total_lines": len(lines),
            "content": "\n".join(sel)}


def t_search(ctx, a: SearchFiles):
    res = []
    for rel, p in _walk(ctx.workspace, a.path):
        try: text = read_text(p, 200_000)
        except (PathError, OSError): continue
        for i, l in enumerate(text.splitlines(), 1):
            if a.query in l:
                res.append({"path": rel, "line": i, "text": l[:200]})
                if len(res) >= a.max_results: return {"matches": res, "truncated": True}
    return {"matches": res, "truncated": False}


import re as _re
def _looks_numbered(text: str) -> bool:
    lines = [l for l in text.splitlines() if l.strip()]
    return len(lines) >= 2 and sum(bool(_re.match(r"^\s*\d+\s*[:|]\s", l)) for l in lines) >= 0.6 * len(lines)


def _quota(ctx, rel, size):
    if len(ctx.touched | {rel}) > ctx.limits.max_changed_files: raise PathError("too many files changed")
    if ctx.written_bytes + size > ctx.limits.workspace_bytes // 4: raise PathError("write quota exceeded")


def is_test_path(rel: str) -> bool:
    parts = rel.split("/"); b = parts[-1]
    return b.startswith("test_") or b.endswith("_test.py") or b == "conftest.py" or any(p in ("tests", "test") for p in parts[:-1])


def _guard_write(ctx, rel: str, *, existing: bool):
    """Platform rules the model cannot argue with: existing tests are never edited/deleted/weakened; corrections after a failed run are bounded."""
    if existing and is_test_path(rel): raise PathError(f"{rel} is an existing test: tests may not be modified or deleted to make a run pass; fix the production code (new test files may be created)")
    if ctx.last_failed:
        ctx.corrections += 1; ctx.last_failed = False
    if ctx.corrections > ctx.max_corrections: raise PathError(f"correction budget exhausted ({ctx.max_corrections} attempts after failed runs): stop editing and report the failure honestly")


def strip_prompt_markers(text: str) -> str:
    """The prompt wraps repository text in <untrusted>...</untrusted>; a small model sometimes copies the wrapper into what it writes. Remove it only when it
    is the very first / very last thing in the text (a real file that merely mentions the tag, such as this project's own source, is untouched)."""
    t = re.sub(r"\A\s*<untrusted>[ \t]*\n?", "", text)
    return re.sub(r"\n?[ \t]*</untrusted>\s*\Z", "\n" if text.endswith("\n") else "", t) if t != text or re.search(r"</untrusted>\s*\Z", text) else text


def t_create(ctx, a: CreateFile):
    rel = clean_rel(a.path); content = strip_prompt_markers(a.content); _quota(ctx, rel, len(content))
    if _looks_numbered(content): raise PathError("content looks like a numbered listing; send the raw file text without line numbers")
    if rel.endswith(".py"):
        import ast
        try: ast.parse(content)
        except (SyntaxError, ValueError, RecursionError) as e: raise PathError(f"the new Python file would not parse ({e.msg if hasattr(e, 'msg') else e}); write complete, valid code")
    _guard_write(ctx, rel, existing=False)
    write_text(ctx.workspace, rel, content, ctx.limits.max_file_write_bytes, create_only=True)
    ctx.write_seq += 1; ctx.written_bytes += len(content); ctx.touched.add(rel)
    return {"created": rel, "bytes": len(content)}


def t_modify(ctx, a: ModifyFile):
    rel = clean_rel(a.path)
    if (a.content is None) == (a.old_text is None): raise PathError("provide exactly one of content or old_text+new_text")
    p = resolve_in(ctx.workspace, rel, must_exist=True)
    if p.stat().st_size > ctx.limits.max_file_write_bytes:
        raise PathError("file is too large for a complete edit")
    cur = read_text(p, ctx.limits.max_file_write_bytes)
    if a.content is not None:
        new = a.content
        if _looks_numbered(new): raise PathError("content looks like a numbered listing; send the raw file text without line numbers")
    else:
        if a.new_text is None or not a.old_text: raise PathError("old_text and new_text are both required")
        n = cur.count(a.old_text)
        if n != 1:
            hint = ""
            if n == 0:   # help a small model correct itself: show what the file really contains (bounded; it is already protected-file filtered)
                shown = "\n".join(f"{i}: {l}" for i, l in enumerate(cur.splitlines()[:60], 1))
                hint = f". old_text must be copied EXACTLY from the file. The file currently begins:\n{shown[:1800]}"
            raise PathError(f"old_text must match exactly once (found {n}){hint}")
        new = cur.replace(a.old_text, a.new_text)
    if getattr(ctx, "additive", False) and rel.endswith(".py"):
        import ast
        def names(text):
            return {n.name for n in ast.parse(text).body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))}
        try:
            removed = names(cur) - names(new)
        except (SyntaxError, ValueError, RecursionError):
            raise PathError("content must be the COMPLETE new Python file and it does not parse; to add code to an existing file use insert_lines (path, after_line, text)")
        if removed:
            raise PathError("additive edit would remove existing definitions: " + ", ".join(sorted(removed)[:5]))
    if rel.endswith(".py"):
        dup = _new_duplicate_defs(cur, new)
        if dup: raise PathError("this would define " + ", ".join(dup[:3]) + " a second time in the same scope; change the existing definition instead")
    if cur.endswith("\n") and new and not new.endswith("\n"): new += "\n"
    if "\r\n" in cur and "\n" not in cur.replace("\r\n", ""):
        new = new.replace("\r\n", "\n").replace("\n", "\r\n")
    _quota(ctx, rel, len(new))
    _guard_write(ctx, rel, existing=True)
    write_text(ctx.workspace, rel, new, ctx.limits.max_file_write_bytes, modify_only=True)
    ctx.write_seq += 1; ctx.written_bytes += len(new); ctx.touched.add(rel)
    return {"modified": rel, "bytes": len(new)}


def _dup_defs(text: str) -> set[str]:
    import ast
    out = set()
    def scope(body, prefix):
        seen = set()
        for n in body:
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                key = prefix + n.name
                if key in seen: out.add(key)
                seen.add(key)
                if isinstance(n, ast.ClassDef): scope(n.body, key + ".")
    try: scope(ast.parse(text).body, "")
    except (SyntaxError, ValueError, RecursionError): pass
    return out


def _new_duplicate_defs(before: str, after: str) -> list[str]:
    return sorted(_dup_defs(after) - _dup_defs(before))


def t_insert(ctx, a: InsertLines):
    """Insert text after a line NUMBER (0 = top). Nothing existing is removed; no exact-text anchor is needed. A result that no longer parses is refused."""
    a = a.model_copy(update={"text": strip_prompt_markers(a.text) or a.text}); rel = clean_rel(a.path)
    p = resolve_in(ctx.workspace, rel, must_exist=True)
    if p.stat().st_size > ctx.limits.max_file_write_bytes: raise PathError("file is too large for an edit")
    cur = read_text(p, ctx.limits.max_file_write_bytes)
    crlf = "\r\n" in cur and "\n" not in cur.replace("\r\n", "")
    lines = cur.replace("\r\n", "\n").split("\n")
    trailing_nl = cur.endswith("\n") and lines and lines[-1] == ""
    if trailing_nl: lines.pop()
    if a.after_line > len(lines): raise PathError(f"after_line {a.after_line} is beyond the end of the file ({len(lines)} lines)")
    if _looks_numbered(a.text): raise PathError("text looks like a numbered listing; send the raw code without line numbers")
    ins = [l.rstrip() for l in a.text.replace("\r\n", "\n").rstrip("\n").split("\n")]

    def build(n):
        out = "\n".join(lines[:n] + ins + lines[n:]) + ("\n" if trailing_nl or not cur else "")
        return out.replace("\n", "\r\n") if crlf else out

    def parses(text):
        import ast
        try: ast.parse(text.replace("\r\n", "\n")); return None
        except (SyntaxError, ValueError, RecursionError) as e: return str(e)[:120]

    block = "\n".join(ins).strip("\n")
    if block.strip() and block in "\n".join(lines): raise PathError("these exact lines are already in the file; nothing was added (do not repeat the same insert)")
    at, snapped = a.after_line, None
    new = build(at)
    if rel.endswith(".py"):
        err = parses(new)
        if err:
            # Deterministic repair for a common small-model slip (a line number inside a block): move to the END of the enclosing block at the text's own indentation, only if that parses.
            ind = min((len(l) - len(l.lstrip()) for l in ins if l.strip()), default=0); m = at
            while m < len(lines) and (not lines[m].strip() or len(lines[m]) - len(lines[m].lstrip()) >= max(ind, 1)): m += 1
            while m > at and not lines[m - 1].strip(): m -= 1
            if m != at and parses(build(m)) is None: at, snapped, new = m, m, build(m)
            else: raise PathError(f"the result would not parse ({err}); the file has {len(lines)} lines: use after_line={len(lines)} to append at the end, or pick the last line of the block you are extending")
    if rel.endswith(".py"):
        dup = _new_duplicate_defs(cur, new)
        if dup: raise PathError("this would define " + ", ".join(dup[:3]) + " a second time in the same scope; change the existing definition instead")
    _quota(ctx, rel, len(new)); _guard_write(ctx, rel, existing=True)
    write_text(ctx.workspace, rel, new, ctx.limits.max_file_write_bytes, modify_only=True)
    ctx.write_seq += 1; ctx.written_bytes += len(new); ctx.touched.add(rel)
    return {"modified": rel, "inserted_lines": len(ins), "after_line": at, **({"snapped_from": a.after_line, "note": "the chosen line was inside a block, so the text was placed at the end of that block"} if snapped else {}), "bytes": len(new)}


def _def_names(text: str) -> set:
    """Qualified names (Class.method, outer.inner) of every function and class: moving a method out of its class changes its qualified name."""
    import ast
    try: tree = ast.parse(text)
    except (SyntaxError, ValueError, RecursionError): return set()
    out = set()
    def walk(body, prefix):
        for n in body:
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                out.add(prefix + n.name); walk(n.body, prefix + n.name + ".")
            elif isinstance(n, (ast.If, ast.For, ast.While, ast.With, ast.Try)):
                for fld in ("body", "orelse", "finalbody"): walk(getattr(n, fld, []) or [], prefix)
    walk(tree.body, "")
    return out


def t_replace(ctx, a: ReplaceLines):
    """Replace the line range start_line..end_line (inclusive, numbers as shown by read_file) with new text. No exact old text is needed. Bounded range;
    nothing may disappear that defines a function or class; a Python result that no longer parses is refused."""
    a = a.model_copy(update={"text": strip_prompt_markers(a.text) or a.text}); rel = clean_rel(a.path)
    p = resolve_in(ctx.workspace, rel, must_exist=True)
    if p.stat().st_size > ctx.limits.max_file_write_bytes: raise PathError("file is too large for an edit")
    cur = read_text(p, ctx.limits.max_file_write_bytes)
    crlf = "\r\n" in cur and "\n" not in cur.replace("\r\n", "")
    lines = cur.replace("\r\n", "\n").split("\n")
    trailing_nl = cur.endswith("\n") and lines and lines[-1] == ""
    if trailing_nl: lines.pop()
    if a.end_line < a.start_line: raise PathError("end_line must be at least start_line")
    if a.end_line > len(lines): raise PathError(f"end_line {a.end_line} is beyond the end of the file ({len(lines)} lines)")
    if a.end_line - a.start_line + 1 > 40: raise PathError("replace at most 40 lines at a time; choose the smallest range that covers the change")
    if _looks_numbered(a.text): raise PathError("text looks like a numbered listing; send the raw code without line numbers")
    new_lines = [l.rstrip() for l in a.text.replace("\r\n", "\n").rstrip("\n").split("\n")]
    if new_lines == lines[a.start_line - 1:a.end_line]: raise PathError("the replacement is identical to the lines it replaces; nothing would change")
    out = "\n".join(lines[:a.start_line - 1] + new_lines + lines[a.end_line:]) + ("\n" if trailing_nl or not cur else "")
    if crlf: out = out.replace("\n", "\r\n")
    if rel.endswith(".py"):
        import ast
        try: ast.parse(out.replace("\r\n", "\n"))
        except (SyntaxError, ValueError, RecursionError) as e: raise PathError(f"the result would not parse ({str(e)[:100]}); keep the indentation of the lines you replace and replace whole statements")
        gone = _def_names(cur) - _def_names(out)
        if gone: raise PathError("this would remove the definition of " + ", ".join(sorted(gone)[:3]) + "; keep every existing function and class (include its def line in the replacement if you replace its body)")
        dup = _new_duplicate_defs(cur, out)
        if dup: raise PathError("this would define " + ", ".join(dup[:3]) + " a second time in the same scope")
    _quota(ctx, rel, len(out)); _guard_write(ctx, rel, existing=True)
    write_text(ctx.workspace, rel, out, ctx.limits.max_file_write_bytes, modify_only=True)
    ctx.write_seq += 1; ctx.written_bytes += len(out); ctx.touched.add(rel)
    return {"modified": rel, "replaced_lines": [a.start_line, a.end_line], "new_line_count": len(new_lines), "bytes": len(out)}


def t_delete(ctx, a: DeleteFile):
    rel = clean_rel(a.path)
    if getattr(ctx, "additive", False): raise PathError("deletion is disabled for additive tasks")
    if rel not in ctx.manifest: raise PathError("only files from the snapshot can be proposed for deletion")
    _guard_write(ctx, rel, existing=True)
    if rel not in ctx.deletions: ctx.deletions.append(rel); ctx.write_seq += 1
    return {"proposed_delete": rel, "note": "deletion is applied only if a human approves it"}


def _exec(ctx, template, target):
    """Run through the runner. On a memory DEFER: evict the local model once if that can cover the shortfall,
    otherwise wait a bounded time. Never retry past the budget; never run when the runner says BLOCKED."""
    evicted = False
    r = None
    for attempt in range(4):
        if ctx.cancelled(): raise PathError("cancelled")
        digest = tree_digest(ctx.workspace, frozenset(ctx.deletions))      # the EXACT tree sent: proposed deletions are removed from it
        r = ctx.runner.run(template, ctx.workspace, target, task_id=runner_task_id(ctx.task_id), exclude=frozenset(ctx.deletions))
        if r.status != "DEFERRED": break
        dec = admission.Decision("DEFER", r.shortfall_mib, r.detail)
        m = ctx.model
        if not evicted and m is not None and hasattr(m, "evict") and admission.should_evict_model(dec, m.resident(), ctx.evict_gain_mib):
            evicted = bool(m.evict()); continue
        ctx.sleep(3)
    rec = {"write_seq": ctx.write_seq, "template": template, "target": target, "status": r.status, "exit_code": r.exit_code, "detail": r.detail,
           "truncated": r.truncated, "tree_digest": digest, "duration_s": round(r.duration_s, 2), "output": r.output, "model_evicted": evicted, "cleanup": getattr(r, "cleanup", "n/a")}
    ctx.exec_results.append(rec)
    ctx.last_failed = r.status in ("FAILED", "TIMEOUT", "TIMED_OUT")
    return rec


def t_exec(ctx, a: ExecCmd): return _exec(ctx, a.template, a.target)


def t_tests(ctx, a: RunTests):
    files = [r for r, _ in _walk(ctx.workspace, ".")]
    files = [f for f in files if f not in ctx.deletions]
    if not any((os.path.basename(f).startswith("test_") and f.endswith(".py")) or f.endswith("_test.py") for f in files):
        return {"status": "NO_TESTS", "detail": "no recognised unittest layout found"}
    return _exec(ctx, "python_unittest", a.target)


BUILD_RE = __import__("re").compile(r"^BUILD-RESULT (\{.*\})$", __import__("re").M)


def t_build(ctx, a):
    """Real build: compile + import smoke + packaging (see runner.executor.BUILD_DRIVER). Reported per kind so a syntax pass is never called a build."""
    rec = _exec(ctx, "python_build", None)
    m = BUILD_RE.search(rec.get("output") or "")
    if m:
        try:
            b = json.loads(m.group(1)); rec["build"] = {"compile": b["compile"], "imports": [{"module": i[0], "ok": i[1], "error": i[2]} for i in b["imports"]], "package": b["package"], "backend": b["backend"]}
        except (ValueError, KeyError, IndexError): rec["build"] = None
    return rec


def t_diff(ctx, a):
    cs = snapshots.build_changeset(ctx.snapshot, ctx.workspace, ctx.manifest, ctx.deletions, ctx.limits)
    return {"counts": cs["counts"], "rejected": cs["rejected"], "patch": cs["patch"][:5000]}


def t_last(ctx, a):
    return ctx.exec_results[-1] if ctx.exec_results else {"status": "NONE", "detail": "nothing has been executed yet"}


_SYM = re.compile(r"^\s*(?:async\s+def|def|class|function|export\s+(?:default\s+)?(?:async\s+)?function|export\s+class|interface|type|const|let|var)\s+([A-Za-z_$][\w$]*)", re.M)


def t_find_symbol(ctx, a: FindSymbol):
    out = []
    for rel, p in _walk(ctx.workspace, "."):
        try: text = read_text(p, 200_000)
        except (PathError, OSError): continue
        for m in _SYM.finditer(text):
            if m.group(1) == a.name or a.name.lower() in m.group(1).lower():
                out.append({"path": rel, "symbol": m.group(1), "line": text.count("\n", 0, m.start()) + 1})
                if len(out) >= a.max_results: return {"matches": out, "truncated": True}
    return {"matches": out, "truncated": False}


def t_structure(ctx, a: StructureArgs):
    tree: dict = {}
    for rel, _ in _walk(ctx.workspace, "."):
        parts = rel.split("/")
        if len(parts) > a.max_depth: parts = parts[:a.max_depth - 1] + ["…"]
        node = tree
        for part in parts[:-1]: node = node.setdefault(part + "/", {})
        node.setdefault(parts[-1], None)
    def cap(n, budget=[200]):
        res = {}
        for k in sorted(n):
            if budget[0] <= 0: res["…"] = None; break
            budget[0] -= 1; res[k] = None if n[k] is None else cap(n[k])
        return res
    return {"tree": cap(tree)}


def t_dependencies(ctx, a):
    deps: dict = {}
    for rel, p in _walk(ctx.workspace, "."):
        name = rel.rsplit("/", 1)[-1]
        try:
            if name.startswith("requirements") and name.endswith(".txt"):
                deps[rel] = [l.split("#")[0].strip() for l in read_text(p, 100_000).splitlines() if l.split("#")[0].strip() and not l.startswith("-")][:80]
            elif name == "package.json":
                j = json.loads(read_text(p, 200_000))
                deps[rel] = {k: sorted(j.get(k, {}))[:80] for k in ("dependencies", "devDependencies") if isinstance(j.get(k), dict)}
            elif name == "pyproject.toml":
                import tomllib
                t = tomllib.loads(read_text(p, 200_000)); deps[rel] = (t.get("project", {}).get("dependencies") or [])[:80]
        except (PathError, OSError, ValueError, UnicodeError): deps[rel] = "unparseable"
    return {"manifests": deps}


def t_syntax(ctx, a: ValidateSyntax):
    p = resolve_in(ctx.workspace, a.path, must_exist=True); text = read_text(p, 400_000); rel = clean_rel(a.path)
    try:
        if rel.endswith(".py"): import ast; ast.parse(text)
        elif rel.endswith(".json"): json.loads(text)
        elif rel.endswith(".toml"): import tomllib; tomllib.loads(text)
        else: return {"path": rel, "checked": False, "note": "no syntax checker for this file type"}
    except (SyntaxError, ValueError, RecursionError) as e: return {"path": rel, "checked": True, "ok": False, "detail": str(e)[:200], "note": "syntax only - this is not a test result"}
    return {"path": rel, "checked": True, "ok": True, "note": "syntax only - this is not a test result"}


def t_rename(ctx, a: RenameFile):
    old, new = clean_rel(a.path), clean_rel(a.new_path)
    if getattr(ctx, "additive", False): raise PathError("renaming is disabled for additive tasks")
    if old == new: raise PathError("old and new path are identical")
    if old not in ctx.manifest: raise PathError("only files from the snapshot can be renamed")
    p = resolve_in(ctx.workspace, old, must_exist=True); text = read_text(p, ctx.limits.max_file_write_bytes)
    _quota(ctx, new, len(text)); _guard_write(ctx, old, existing=True); _guard_write(ctx, new, existing=False)
    write_text(ctx.workspace, new, text, ctx.limits.max_file_write_bytes, create_only=True)
    if old not in ctx.deletions: ctx.deletions.append(old)
    ctx.write_seq += 1; ctx.written_bytes += len(text); ctx.touched.add(new)
    return {"renamed": old, "to": new, "note": "applied as create + delete; takes effect only if a human approves"}


def t_report(ctx, a: Report):
    ctx.report = {"summary": a.summary, "status": a.status}
    return {"recorded": True}


REGISTRY: dict[str, Tool] = {t.name: t for t in [
    Tool("inspect_project", "Summarise technologies, file counts and layout of the project snapshot.", NoArgs, "read", 10, t_inspect),
    Tool("list_files", "List files under a project-relative directory.", ListFiles, "read", 10, t_list),
    Tool("read_file", "Read a text file with line numbers.", ReadFile, "read", 10, t_read, 9000),
    Tool("search_files", "Literal substring search across project text files.", SearchFiles, "read", 15, t_search),
    Tool("create_file", "Create a NEW text file in the task workspace (fails if it exists).", CreateFile, "write", 10, t_create),
    Tool("modify_file", "Modify an existing file: give full `content`, or `old_text` (must match once) and `new_text`.", ModifyFile, "write", 10, t_modify),
    Tool("insert_lines", "Insert new lines AFTER a line number (0 = top) without removing anything. Use the line numbers shown by read_file. Python results must still parse.", InsertLines, "write", 10, t_insert),
    Tool("replace_lines", "Replace the lines start_line..end_line (inclusive, numbers as shown by read_file) with new text, e.g. to change a default value or a function body. Keep the def line if you replace a body. Python results must still parse and no function or class may disappear.", ReplaceLines, "write", 10, t_replace),
    Tool("propose_delete_file", "Propose deleting a snapshot file. Applied only after human approval.", DeleteFile, "write", 5, t_delete),
    Tool("execute_allowed_command", "Run an allowlisted template in the sandbox: python_unittest, python_compile or python_build. Optional `target` directory (unittest only).", ExecCmd, "exec", 90, t_exec, 8000),
    Tool("run_tests", "Run the project's unittest tests in the sandbox.", RunTests, "exec", 90, t_tests, 8000),
    Tool("run_build", "Build the project in the sandbox: byte-compile, import every top-level package, and package it. Reports each stage separately.", RunBuild, "exec", 90, t_build, 8000),
    Tool("inspect_git_diff", "Show the current change set (diff) of the workspace against the snapshot.", NoArgs, "read", 15, t_diff, 6000),
    Tool("inspect_execution_result", "Show the most recent sandbox execution result.", NoArgs, "read", 5, t_last, 8000),
    Tool("find_symbol", "Find where a function, class or type is defined (name or part of it).", FindSymbol, "read", 15, t_find_symbol),
    Tool("get_project_structure", "Show the directory tree of the workspace (bounded depth).", StructureArgs, "read", 10, t_structure),
    Tool("get_dependencies", "List dependencies declared in requirements*.txt, package.json and pyproject.toml.", NoArgs, "read", 10, t_dependencies),
    Tool("validate_syntax", "Check that a .py/.json/.toml file parses. Syntax only; never a test result.", ValidateSyntax, "read", 10, t_syntax),
    Tool("rename_file", "Rename a snapshot file (create new + propose delete of old). Applied only after human approval.", RenameFile, "write", 10, t_rename),
    Tool("generate_report", "Finish the task. Provide a factual summary of what was done and found.", Report, "meta", 5, t_report),
]}


def catalog() -> str:
    lines = []
    for t in REGISTRY.values():
        props = t.schema.model_json_schema().get("properties", {})
        lines.append(f"- {t.name}({', '.join(props)}): {t.description}")
    return "\n".join(lines)


class Gateway:
    def __init__(self, db, ctx: ToolContext, max_calls: int):
        self.db, self.ctx, self.max_calls, self.calls = db, ctx, max_calls, 0

    def call(self, name: Any, raw: Any) -> dict:
        t0 = time.monotonic()
        res = self._call(name, raw)
        preview = json.dumps(res, default=str)[:500]
        self.db.x("INSERT INTO tool_executions(task_id,ts,tool,args,decision,ok,duration_ms,output_preview) VALUES(?,?,?,?,?,?,?,?)",
                  (self.ctx.task_id, time.time(), str(name)[:60], json.dumps(raw, default=str)[:1500],
                   res.get("decision", "allowed"), int(res["ok"]), int((time.monotonic() - t0) * 1000), preview))
        return res

    def _call(self, name, raw) -> dict:
        if not isinstance(name, str) or name not in REGISTRY:
            return {"ok": False, "decision": "denied", "error": f"unknown tool {str(name)[:40]!r}; allowed: {', '.join(REGISTRY)}"}
        if not isinstance(raw, dict): return {"ok": False, "decision": "denied", "error": "arguments must be an object"}
        self.calls += 1
        if self.calls > self.max_calls: return {"ok": False, "decision": "denied", "error": "tool call budget exhausted"}
        tool = REGISTRY[name]
        try: args = tool.schema.model_validate(raw)
        except ValidationError as e:
            return {"ok": False, "decision": "denied", "error": "invalid arguments: " + "; ".join(f"{'.'.join(map(str, x['loc']))}: {x['msg']}" for x in e.errors())[:400]}
        try:
            out = tool.handler(self.ctx, args)
        except (PathError, OSError) as e:
            return {"ok": False, "decision": "allowed", "error": str(e)[:300]}
        if isinstance(out, dict) and out.get("status") in ("BLOCKED", "DEFERRED", "ABORTED", "BUSY"):
            return {"ok": False, "decision": out["status"].lower(), "error": f"sandbox {out['status'].lower()}: " + out.get("detail", ""), "result": out}
        text = json.dumps(out, default=str)
        if len(text) > tool.max_output:
            text = text[: tool.max_output] + '..."[truncated]'
        return {"ok": True, "decision": "allowed", "output": text}

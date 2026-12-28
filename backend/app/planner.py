"""Platform-side planning for PLAIN editing requests ("add a method X to file Y", "change the default of Z", "mention W in README.md").

A small local model is unreliable at open-ended tool loops but reasonable at one focused edit. So the platform, not the model, decides the structure:
  1. which files the request is about (explicit paths in the request; otherwise files that define the identifiers it names),
  2. one step per file, in the order the request names them, each with ONLY the tools that step needs and ONLY that file as the write target,
  3. what must be true when the step is done (names/phrases the request asked for), checked by the platform after every edit.
Everything the model writes still goes through the same tool gateway (path policy, protected files, quotas, parse checks, duplicate guards).
Requests that need execution (run/debug/fix failing tests/build) are NOT planned here: they use the general tool loop."""
import re
from dataclasses import dataclass, field

from .protected import path_reason
from .safefs import PathError, read_text, resolve_in

EXT = r"py|md|rst|txt|json|toml|ya?ml|js|jsx|ts|tsx|html|css|sh|cfg|ini|go|rs|java|c|h|cpp"
PATH_RE = re.compile(rf"(?<![\w./-])((?:[\w.-]+/)*[\w-]+(?:\.[\w-]+)*\.(?:{EXT}))(?![\w/-])")
NEEDS_EXECUTION = re.compile(r"\b(?:(?:run|execute|re-?run)\s+(?:the\s+|all\s+|my\s+|our\s+|this\s+)?(?:unit\s+|test\s+)?(?:tests?|test suite|suite|pytest|script|app|application|program|command|build|code|it|them)\b|(?:please\s+|then\s+|and\s+)(?:run|execute)\b|^\s*(?:run|execute)\b|debug|failing|fails?|traceback|stack ?trace|broken|bug|compile (?:error|failure|the)|(?:fix|repair) the build|build (?:fails?|error|failure|the (?:project|app|code))|does(?:n't| not) (?:build|compile))\b", re.I | re.M)       # "a run of newlines" is a noun, not a request to execute anything
CREATE_VERB = re.compile(r"\b(create|new file|write a new|make a new)\b", re.I)
NEGATION = re.compile(r"(?i)\b(?:do not|don't|dont|without|never|keep|preserve|leave)\b[^.]*\.?")
REPLACE_VERB = re.compile(r"\b(change|modify|update|replace|make|set|round|rename|increase|decrease|switch)\b", re.I)
ADD_VERB = re.compile(r"\b(add|append|introduce|extend|insert|create|define)\b", re.I)
CLI_HINT = re.compile(r"\b(subcommand|sub-command|command-line (?:flag|option|argument)|--[a-z][\w-]*|argparse)\b", re.I)
DOC_SUFFIX = (".md", ".rst", ".txt")
STOP = {"that", "which", "with", "to", "in", "named", "called", "for", "and", "returns", "so", "this", "the", "a", "an", "of", "on", "it", "is", "as", "by", "from", "if", "when", "should", "must", "will", "can", "my", "our", "your", "new"}


@dataclass
class Step:
    path: str
    exists: bool
    kind: str                       # create | insert | replace | docs | cli
    max_edits: int = 1
    expect_defs: list = field(default_factory=list)       # [(kind, name)] kind in def|class|name
    expect_text: list = field(default_factory=list)       # phrases that must appear (case-insensitive)
    expect_value: str | None = None                       # a new literal ("... from 5 to 3")
    scope: str = ""                                       # the part of the request that concerns THIS file (multi-file requests)
    sigs: dict = field(default_factory=dict)              # name -> requested parameter names, from "name(a, b)" in the request


def _mentions(prompt):
    return [m.group(1) for m in PATH_RE.finditer(prompt)]


def targets(prompt: str, manifest: dict, root) -> list:
    """Ordered, de-duplicated (path, exists) pairs. Only paths inside the snapshot, or clearly requested NEW files with a safe name."""
    base: dict = {}
    for p in manifest:
        base.setdefault(p.rsplit("/", 1)[-1], []).append(p)
    out, seen = [], set()
    for tok in _mentions(prompt):
        if tok in manifest: path, ex = tok, True
        elif len(base.get(tok.rsplit("/", 1)[-1], [])) == 1 and "/" not in tok: path, ex = base[tok][0], True
        elif CREATE_VERB.search(prompt) and re.search(r"\b(file|test|module)\b", prompt, re.I) and not tok.startswith(("/", "..")) and ".." not in tok.split("/") and not path_reason(tok):
            path, ex = tok, False
        else: continue
        if path not in seen: seen.add(path); out.append((path, ex))
    if re.search(r"\breadme\b", prompt, re.I) and not any(p.lower().startswith("readme") for p, _ in out):
        for p in manifest:
            if p.lower() in ("readme.md", "readme.rst", "readme.txt") and p not in seen: out.append((p, True)); seen.add(p); break
    if not out:                                           # no path named: the files that DEFINE the identifiers the request names
        for name in identifiers(prompt):
            for p in definers(name, manifest, root):
                if p not in seen: seen.add(p); out.append((p, True))
    return out[:4]


def identifiers(prompt: str) -> list:
    ids = re.findall(r"\b([A-Za-z_]\w*)\s*\(", prompt) + re.findall(r"\b([a-z]+(?:_[a-z0-9]+)+|[A-Z][a-z]+(?:[A-Z][a-z0-9]+)+)\b", prompt)
    out = []
    for i in ids:
        if i not in out and len(i) >= 4 and i not in ("self", "None", "True", "False", "print", "sorted", "list"): out.append(i)
    return out[:8]


def definers(name: str, manifest: dict, root, limit=3) -> list:
    pat = re.compile(rf"^\s*(?:async\s+)?(?:def|class)\s+{re.escape(name)}\b", re.M)
    found = []
    for p in sorted(manifest):
        if not p.endswith(".py") or len(found) >= limit: continue
        try: txt = read_text(resolve_in(root, p, must_exist=True), 65536)
        except (OSError, PathError): continue
        if pat.search(txt): found.append(p)
    return found


def classify(prompt: str, path: str, exists: bool) -> str:
    if not exists: return "create"
    if path.lower().endswith(DOC_SUFFIX): return "docs"
    if CLI_HINT.search(prompt) and ADD_VERB.search(prompt): return "cli"
    core = NEGATION.sub(" ", prompt)
    if REPLACE_VERB.search(core) and not re.search(r"\b(add|append|introduce)\b", core, re.I): return "replace"
    if re.search(r"\b(change|modify|update)\b", core, re.I) and not re.search(r"\badd(?:ing)?\s+(?:a|an|the)\b", core, re.I): return "replace"
    return "insert"


def expectations(prompt: str, kind: str, path: str) -> dict:
    core = NEGATION.sub(" ", prompt)
    defs, text = [], []
    if kind in ("insert", "create", "cli", "replace"):
        for m in re.finditer(r"\b(function|method|class)\s+`?([A-Za-z_]\w*)", core):
            if m.group(2).lower() in STOP: continue
            if kind == "replace" and m.group(1) != "class": continue
            defs.append(("class" if m.group(1) == "class" else "def", m.group(2)))
        for m in re.finditer(r"\bfield\s+`?([A-Za-z_]\w*)", core): defs.append(("name", m.group(1)))
        for m in re.finditer(r"\b([A-Z][A-Z0-9_]{2,})\s*=", core): defs.append(("name", m.group(1)))
        for m in re.finditer(r"\b(?:subcommand|command)\s+(?:named|called)\s+`?['\"]?([\w-]+)", core): defs.append(("name", m.group(1)))
        if kind == "create" and path.endswith(".py") and re.search(r"\btest", core, re.I) and "/test" in "/" + path: defs.append(("def", "test_"))
        if kind == "cli":
            for m in re.finditer(r"\b([A-Za-z_]\w*)\s*\(", core):
                if m.group(1) not in ("self", "print") and m.group(1) not in [d[1] for d in defs]: defs.append(("name", m.group(1)))
            for m in re.finditer(r"\bfunction\s+([A-Za-z_]\w*)\s+imported", core): defs.append(("name", m.group(1)))
        for m in re.finditer(r"(?<!\w)'([^']{3,40})'(?!\w)|\"([^\"]{3,40})\"", core):
            lit = (m.group(1) or m.group(2)).strip()
            if lit and kind != "cli" and lit not in [d[1] for d in defs]: text.append(lit)
    if kind == "docs":
        for m in re.finditer(r"\bmention(?:ing)?\s+`?([A-Za-z_][\w.]*(?:\(\))?)", core): text.append(m.group(1))
        for m in re.finditer(r"(?<![\w./-])([a-z]+(?:_[a-z0-9]+)+)(?![\w./-])", core):                  # a snake_case name in the request must be written into the docs
            if m.group(1) not in text: text.append(m.group(1))
        for m in re.finditer(r"(?<!\w)'([^']{3,40})'(?!\w)|\"([^\"]{3,40})\"|`([^`]{3,40})`", core):
            lit = (m.group(1) or m.group(2) or m.group(3)).strip()
            if lit and lit not in text: text.append(lit)
        for m in re.finditer(r"\b(?:describ|explain)\w*\s+(?:the\s+)?(?:two\s+)?[\w -]*?\b(?:subcommands?|options?)\b[^.]*?,\s*([a-z_][\w-]*)\s+and\s+([a-z_][\w-]*)", core, re.I): text += [m.group(1), m.group(2)]
    value = None
    m = re.search(r"\bfrom\s+(\S+?)\s+to\s+(\S+?)(?:[.,;]|$|\s)", core)
    if m and kind == "replace": value = m.group(2).strip("'\"`")
    m2 = re.search(r"\b(?:to|of)\s+(\d+(?:\.\d+)?)\b", core) if kind == "replace" and not value else None
    if m2 and re.search(r"\bdefault\b|\bwidth\b|\bn\b", core): value = m2.group(1)
    return {"defs": defs, "text": text, "value": value}


CLAUSE_SPLIT = re.compile(r"(?:(?<=[.;])\s+|,?\s+and\s+(?=(?:also\s+)?(?:add|mention|update|change|create|document|write|put|include|extend|append|introduce|modify|rename|set|make|remove|fix|explain|describe)\b)|,\s+then\s+)", re.I)


def scope_for(prompt: str, path: str, ntargets: int) -> str:
    """With several target files, the clauses that name this file (fallback: the whole request)."""
    if ntargets < 2: return prompt
    base = path.rsplit("/", 1)[-1]
    hit = [c for c in CLAUSE_SPLIT.split(prompt) if c and (path in c or base in c)]
    return " ".join(hit).strip() or prompt


def signatures(text: str) -> dict:
    out = {}
    for m in re.finditer(r"\b([A-Za-z_]\w*)\(([^()]*)\)", text):
        names = [re.split(r"[=:\s]", a.strip(), maxsplit=1)[0] for a in m.group(2).split(",") if a.strip()]
        if all(re.fullmatch(r"\*{0,2}[A-Za-z_]\w*", n) for n in names): out[m.group(1)] = [n for n in names if n not in ("self", "cls")]
    return out


def plan(prompt: str, manifest: dict, root, read_only: bool) -> list | None:
    """None = not a plain editing request (use the general loop)."""
    if read_only or NEEDS_EXECUTION.search(prompt): return None
    tg = targets(prompt, manifest, root)
    if not tg: return None
    steps = []
    for path, ex in tg:
        sc = scope_for(prompt, path, len(tg)); kind = classify(sc, path, ex)
        e = expectations(sc, kind, path)
        if kind == "cli":      # two anchored micro-steps: register the subcommand, then handle it
            reg = [d for d in e["defs"] if d[0] == "name" and re.search(rf"(?:named|called)\s+`?['\"]?{re.escape(d[1])}\b", prompt)] or e["defs"][:1]
            handler = [d for d in e["defs"] if d not in reg]
            steps.append(Step(path, ex, "cli_register", 2, reg, [], None)); steps.append(Step(path, ex, "cli_branch", 2, handler, [], None))
        else: steps.append(Step(path, ex, kind, 2, e["defs"], e["text"], e["value"], sc, {n: v for n, v in signatures(sc).items() if ("def", n) in e["defs"]}))
    return steps


def _params(code: str, name: str):
    """Parameter names of the definition called `name` (a method's leading self/cls is dropped; on a plain function it is kept, because there it is an error)."""
    import ast
    tree = _parse(code)
    if tree is None: return None
    methods = {id(f) for c in ast.walk(tree) if isinstance(c, ast.ClassDef) for f in c.body}
    for n in ast.walk(tree):
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == name:
            a = n.args; names = [x.arg for x in a.posonlyargs + a.args + a.kwonlyargs]
            if a.vararg: names.append("*" + a.vararg.arg)
            if a.kwarg: names.append("**" + a.kwarg.arg)
            return [x for i, x in enumerate(names) if not (i == 0 and id(n) in methods and x in ("self", "cls"))]
    return None


def missing(step: Step, before: str, after: str) -> list:
    """What the request asked for that the file does not (yet) contain. Empty list = the step's expectations are met."""
    miss, low = [], after.lower()
    for kind, name in step.expect_defs:
        if kind == "def" and name == "test_":
            if not re.search(r"^\s*def test_\w*", after, re.M): miss.append("a test function whose name starts with test_")
        elif kind == "def":
            if not re.search(rf"^\s*(?:async\s+)?def\s+{re.escape(name)}\b", after, re.M): miss.append(f"a definition of {name}")
        elif kind == "class":
            if not re.search(rf"^\s*class\s+{re.escape(name)}\b", after, re.M): miss.append(f"a class {name}")
        elif not re.search(rf"\b{re.escape(name)}\b", after) or (before and len(re.findall(rf"\b{re.escape(name)}\b", after)) <= len(re.findall(rf"\b{re.escape(name)}\b", before)) and step.kind in ("insert", "cli", "create")):
            miss.append(f"{name} (it is not in the new code yet)")
    for kind2, name2 in step.expect_defs:
        if kind2 == "name" and step.kind == "cli_register" and len(re.findall(rf"add_parser\(\s*['\"]{re.escape(name2)}['\"]", after)) > 1: miss.append(f"the subcommand {name2} is registered more than once; it must be registered exactly once")
    for name, want in step.sigs.items():
        got = _params(after, name)
        if got is not None and got != want: miss.append(f"the parameters of {name} must be ({', '.join(want)}), not ({', '.join(got)})")
    for t in step.expect_text:
        if t.lower() not in low: miss.append(f"the text {t!r}")
    if step.expect_value:
        added = [l for l in after.splitlines() if l not in set(before.splitlines())]
        if not any(step.expect_value in l for l in added): miss.append(f"the new value {step.expect_value}")
    return miss


def numbered(text: str, cap: int = 7000, symbols=()) -> str:
    lines = text.splitlines()
    full = "\n".join(f"{i}: {l}" for i, l in enumerate(lines, 1))
    if len(full) <= cap: return full
    keep = set(range(1, min(len(lines), 12) + 1)) | set(range(max(1, len(lines) - 25), len(lines) + 1))
    for i, l in enumerate(lines, 1):
        if re.match(r"\s*(?:async\s+)?(?:def|class)\s", l) or any(s and s in l for s in symbols): keep |= set(range(max(1, i - 1), min(len(lines), i + 8) + 1))
    out, prev = [], 0
    for i in sorted(keep):
        if i != prev + 1: out.append("...")
        out.append(f"{i}: {lines[i - 1]}"); prev = i
    return "\n".join(out)[:cap]


def related(prompt: str, target: str, manifest: dict, root, cap: int = 1800) -> list:
    """Short excerpts of OTHER files that define identifiers the request names (for example the module a new test must import)."""
    out, used, seen = [], 0, {target}
    for name in identifiers(prompt):
        for p in definers(name, manifest, root, 2):
            if p in seen: continue
            seen.add(p)
            try: txt = read_text(resolve_in(root, p, must_exist=True), 20000)
            except (OSError, PathError): continue
            m = re.search(rf"^\s*(?:async\s+)?(?:def|class)\s+{re.escape(name)}\b", txt, re.M)
            lines = txt.splitlines(); start = txt[:m.start()].count("\n") if m else 0
            exc = "\n".join(lines[start:start + 14])[:700]
            mod = p[:-3].replace("/", ".") if p.endswith(".py") else p
            used += len(exc) + len(p)
            if used > cap: return out
            out.append({"file": p, "import_as": mod, "excerpt": exc})
    return out


EXAMPLES = {
    "cli_register": 'Write ONLY the line(s) that register the new subcommand with the SAME variable the existing add_parser lines use: {"tool":"insert_lines","args":{"path":"%(p)s","text":"    sub.add_parser(\\"name\\")"}} (add any add_argument lines the task needs). The platform chooses the position.',
    "cli_branch": 'Write ONLY the new branch that handles the subcommand, in the style of the existing branches: {"tool":"insert_lines","args":{"path":"%(p)s","text":"elif args.cmd == \\"name\\":\\n    print(result)"}}. It must start with elif. The platform chooses the position and indentation.',
    "insert": 'insert_lines adds code AFTER a line number: {"tool":"insert_lines","args":{"path":"%(p)s","after_line":%(n)d,"text":"    def name(self):\\n        return 1"}}. A new method goes after the LAST line of its class; a new function after the last line of the file (after_line=%(n)d). text is the new code only, with its own indentation.',
    "replace": 'replace_lines changes existing lines: {"tool":"replace_lines","args":{"path":"%(p)s","start_line":3,"end_line":4,"text":"def f(x, n=5):\\n    return x"}}. Choose the smallest range, keep indentation, and include the def line if you replace a function body.',
    "docs": 'insert_lines adds Markdown AFTER a line number: {"tool":"insert_lines","args":{"path":"%(p)s","after_line":%(n)d,"text":"\\n## Section\\n\\nText."}}. Append at the end with after_line=%(n)d and keep all existing text.',
    "create": '{"tool":"create_file","args":{"path":"%(p)s","content":"<the complete new file>"}}',
    "cli": 'Edit in small steps. insert_lines adds code after a line number; replace_lines changes lines: {"tool":"insert_lines","args":{"path":"%(p)s","after_line":%(n)d,"text":"    code"}}. Typical: one edit registers the subcommand, another adds the branch that handles it. When everything the task asked for is in the file, reply {"tool":"finish","args":{}}.',
}
TOOLS = {"cli_register": ("read_file", "insert_lines"), "cli_branch": ("read_file", "insert_lines"), "insert": ("read_file", "insert_lines", "replace_lines"), "docs": ("read_file", "insert_lines", "modify_file"), "replace": ("read_file", "replace_lines", "modify_file"), "create": ("read_file", "create_file"), "cli": ("read_file", "insert_lines", "replace_lines")}


# ---------------------------------------------------------------- deterministic placement: the platform picks the line and the indentation, the model writes the code
def _parse(text):
    import ast
    try: return ast.parse(text)
    except (SyntaxError, ValueError, RecursionError): return None


def place(st, prompt: str, cur: str):
    """(after_line, indent, blank_lines_before) for an insert/docs step, or None when the model must choose (non-Python target, nothing to anchor on)."""
    import ast
    lines = cur.split("\n")
    if lines and lines[-1] == "": lines.pop()
    n = len(lines)
    if st.kind == "docs": return (n, 0, 1 if n and lines[-1].strip() else 0)
    if st.kind not in ("insert", "cli_register", "cli_branch") or not st.path.endswith(".py"): return None
    tree = _parse(cur)
    if tree is None: return None
    if st.kind in ("cli_register", "cli_branch"):
        fns = [f for f in ast.walk(tree) if isinstance(f, ast.FunctionDef) and any(isinstance(c, ast.Call) and isinstance(c.func, ast.Attribute) and c.func.attr == "parse_args" for c in ast.walk(f))]
        if not fns: return None
        f = fns[0]
        if st.kind == "cli_register":
            for stmt in f.body:
                if any(isinstance(c, ast.Call) and isinstance(c.func, ast.Attribute) and c.func.attr == "parse_args" for c in ast.walk(stmt)): return (stmt.lineno - 1, stmt.col_offset, 0)
            return None
        chain = next((x for x in f.body if isinstance(x, ast.If) and re.search(r"cmd|command", ast.dump(x.test))), None)
        if chain is None: return None
        last = chain
        while len(last.orelse) == 1 and isinstance(last.orelse[0], ast.If): last = last.orelse[0]
        if last.orelse: return None                         # a bare `else:` ends the chain: let the model decide
        return (chain.end_lineno, chain.col_offset, 0)
    classes = {c.name: c for c in tree.body if isinstance(c, ast.ClassDef)}
    owner = None
    for m in re.finditer(r"\b(?:to|in|of|on|into|for)\s+(?:the\s+)?(?:class\s+)?`?([A-Z][A-Za-z0-9_]*)`?", prompt):
        if m.group(1) in classes: owner = classes[m.group(1)]; break
    wants_field = re.search(r"\bfield\b", prompt, re.I) and not re.search(r"\b(function|method)\s+`?\w+", prompt)
    wants_method = re.search(r"\bmethod\b", prompt, re.I)
    if owner is not None and (wants_field or wants_method):
        ind = owner.body[0].col_offset if owner.body else 4
        if wants_field:
            fields = [b for b in owner.body if isinstance(b, (ast.AnnAssign, ast.Assign))]
            if fields: return (fields[-1].end_lineno, ind, 0)
            return (owner.body[0].lineno - 1 if not (isinstance(owner.body[0], ast.Expr)) else owner.body[0].end_lineno, ind, 0)
        return (owner.end_lineno, ind, 1)
    if owner is None and wants_method: return None
    if re.search(r"\b(function|constant|variable)\b", prompt, re.I) or st.expect_defs:
        body = list(tree.body)
        while body and isinstance(body[-1], ast.If) and "__name__" in ast.dump(body[-1].test): body.pop()
        after = body[-1].end_lineno if body else 0
        return (after, 0, 2 if after else 0)
    return None


def repair_string_newlines(text: str) -> str:
    """JSON carried `'\\n'.join(x)` as a real newline inside a Python string literal. If (and only if) that is what broke the code, put the escape back."""
    ls, out, i = text.split("\n"), [], 0
    while i < len(ls):
        l = ls[i]
        for q in ("'", '"'):
            if i + 1 < len(ls) and l.count(q) % 2 == 1 and ls[i + 1].lstrip().startswith(q) and "'''" not in l and '"""' not in l:
                l = l + "\\n" + ls[i + 1].lstrip(); i += 1; break
        out.append(l); i += 1
    return "\n".join(out)


def fix_code(text: str, path: str) -> str:
    """Return the text unchanged unless a Python fragment fails to parse AND the newline-in-string repair makes it parse."""
    import textwrap
    if not path.endswith(".py") or _parse(textwrap.dedent(text.strip("\n"))) is not None: return text
    fixed = repair_string_newlines(text)
    return fixed if fixed != text and _parse(textwrap.dedent(fixed.strip("\n"))) is not None else text


def reindent(text: str, indent: int, blank_before: int) -> str:
    import textwrap
    body = textwrap.dedent(text.replace("\r\n", "\n").strip("\n"))
    pad = " " * indent
    out = "\n".join((pad + l) if l.strip() else "" for l in body.split("\n"))
    return "\n" * blank_before + out


def spans(cur: str, prompt: str) -> list:
    """Line ranges of the functions/methods the request names, so a replacement can pick the right lines."""
    import ast
    tree = _parse(cur)
    if tree is None: return []
    want = {i.split(".")[-1] for i in re.findall(r"\b[A-Za-z_][\w.]*", prompt)} | ({"main"} if re.search(r"subcommand|command-line|argparse", prompt, re.I) else set())
    out = []
    for n in ast.walk(tree):
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name in want: out.append(f"{n.name}: lines {n.lineno}-{n.end_lineno}; the def line is {n.lineno}, its body is lines {n.body[0].lineno}-{n.end_lineno} (to change only the body, replace the body lines)")
    return out[:6]


def align_replace(cur: str, start: int, end: int, text: str):
    """The model often gives only the new BODY while pointing start_line at the `def` line. If the replacement does not itself begin with a def/decorator, keep the signature line."""
    import ast
    if not text.strip() or re.match(r"\s*(?:async\s+def|def|class|@)\b", text.lstrip()): return start, end
    tree = _parse(cur)
    if tree is None: return start, end
    for n in ast.walk(tree):
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.lineno == start and start < n.end_lineno:
            if n.body and n.body[0].lineno > start: return n.body[0].lineno, max(end, n.body[0].lineno)
    return start, end


def dedupe_registrations(text: str) -> str:
    """One insert may register a given subcommand once: later add_parser(...) lines naming the same command are dropped (a duplicate is an argparse conflict at run time)."""
    seen, out = set(), []
    for line in text.split("\n"):
        m = re.search(r"add_parser\(\s*['\"]([\w-]+)['\"]", line)
        if m:
            if m.group(1) in seen: continue
            seen.add(m.group(1))
        out.append(line)
    return "\n".join(out)


def normalize_signatures(text: str, sigs: dict, is_method: bool) -> str:
    """The request states the signature (`name(a, b)`). A module-level function must not start with self/cls, a method must; repair exactly that slip, nothing else."""
    for name, want in sigs.items():
        pat = re.compile(rf"(def\s+{re.escape(name)}\s*\()([^)]*)(\))")
        def fix(m):
            params = [x.strip() for x in m.group(2).split(",") if x.strip()]
            if not is_method and params and params[0] in ("self", "cls") and [x.split("=")[0].split(":")[0].strip() for x in params[1:]] == want: params = params[1:]
            elif is_method and (not params or params[0] not in ("self", "cls")) and [x.split("=")[0].split(":")[0].strip() for x in params] == want: params = ["self"] + params
            else: return m.group(0)
            return m.group(1) + ", ".join(params) + m.group(3)
        text = pat.sub(fix, text, count=1)
    return text

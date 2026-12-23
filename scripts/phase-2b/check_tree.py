"""Local Markdown links, formatting, syntax, secret indicators and file inventory."""

import argparse
import ast
import re
import sys
from pathlib import Path
from urllib.parse import unquote, urlsplit

# Isolated Python excludes the script directory from its module search path.
sys.path.insert(0, str(Path(__file__).resolve().parent))

from validate import FILES, ROOT, read_file, require

DOCUMENTS = {
    "README", "REPOSITORY_AUDIT", "WORKER_IDENTITY_DESIGN", "ROOTLESS_DOCKER_DESIGN",
    "SUPPLY_CHAIN_VERIFICATION", "DEPENDENCY_MATRIX", "ISOLATION_READINESS",
    "WORKER_FILESYSTEM_DESIGN", "RESOURCE_GOVERNANCE", "SECURITY_CONTROL_BLUEPRINT",
    "PHASE_2C_READINESS_PLAN", "PHASE_2B_COMPLETION_REPORT",
}
EXPECTED = {
    "config": FILES,
    "docs": {name + ".md" for name in DOCUMENTS},
    "scripts": {"validate.py", "inspect_host.py", "verify_sources.py", "check_tree.py"},
    "tests": {"test_controls.py", "test_files.py", "test_integration.py"},
}
CREDENTIAL_PATTERN = re.compile(
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----|(?:AKIA|ASIA)[A-Z0-9]{16}|"
    r"(?:ghp_|github_pat_|sk-[A-Za-z0-9_-]{4})[a-zA-Z0-9_-]{20,}|"
    r"(?i:https?://[^/\s:]+:[^/\s@]+@)|"
    r"(?im:^\s*(?:export\s+)?[a-z0-9_]*(?:password|api_key|secret|token)"
    r"\s*=\s*['\"]?[\w./+=-]{8,})"
)


def check_file(relative, source):
    require(source.endswith("\n"), f"{relative}: missing final newline")
    require(not CREDENTIAL_PATTERN.search(source), f"{relative}: possible credential")
    for number, line in enumerate(source.splitlines(), start=1):
        require(line.rstrip() == line and "\t" not in line, f"{relative}:{number}: whitespace")
    if relative.endswith(".py"):
        ast.parse(source, filename=relative)
        compile(source, relative, "exec")
        require(max(map(len, source.splitlines())) <= 110, f"{relative}: >110 columns")
    if relative.endswith(".example"):
        require(not re.search(r"(?<![\w.-])/(?:home|Users)/", source),
                f"{relative}: personal path")


def check_links(relative, source):
    require(source.startswith("# "), f"{relative}: missing document heading")
    require(source.count("\n" + chr(96) * 3) % 2 == 0, f"{relative}: unbalanced code fence")
    local = 0
    remote = 0
    for href in re.findall(r"\[[^\]\n]*\]\(([^)\n]+)\)", source):
        url = urlsplit(href)
        if url.scheme == "https" and url.hostname:
            remote += 1
            continue
        require(not url.scheme and not url.netloc and not url.path.startswith("/"),
                f"{relative}: unsupported URL")
        origin = ROOT / relative
        target = (origin.parent / unquote(url.path)).resolve() if url.path else origin
        require(target.is_relative_to(ROOT) and target.is_file(), f"{relative}: broken link {href}")
        if url.fragment:
            content = read_file(ROOT, target.relative_to(ROOT).as_posix())
            headings = re.findall(r"^#+ (.+)$", content, re.M)
            anchors = {re.sub(r"[^\w -]", "", h.lower()).replace(" ", "-") for h in headings}
            require(unquote(url.fragment) in anchors, f"{relative}: invalid anchor {href}")
        local += 1
    return local, remote


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--release", action="store_true",
                        help="also check public documentation links and the release scanner")
    args = parser.parse_args()
    local = remote = count = 0
    for kind, names in EXPECTED.items():
        parent = Path(kind) / "phase-2b"
        require({p.name for p in (ROOT / parent).iterdir()} == names, f"{parent}: unexpected inventory")
        for name in sorted(names):
            relative = (parent / name).as_posix()
            source = read_file(ROOT, relative)
            check_file(relative, source)
            if kind == "docs":
                links, external = check_links(relative, source)
                local += links
                remote += external
            count += 1
    if args.release:
        for folder in (ROOT, ROOT / "docs", ROOT / "docs/security"):
            for path in sorted(folder.glob("*.md")):
                relative = path.relative_to(ROOT).as_posix()
                links, external = check_links(relative, read_file(ROOT, relative))
                local += links
                remote += external
                count += 1
        scanner = "scripts/security/audit_release.py"
        check_file(scanner, read_file(ROOT, scanner))
        count += 1
    print(f"Checked {count} files and {local} local links. {remote} external references excluded.")


if __name__ == "__main__":
    main()

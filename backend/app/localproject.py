"""Selecting one of YOUR directories as a project (standard local mode).

A browser cannot hand a backend an absolute path, and the API must never gain authority over your repositories, so selection happens in a LOCAL helper that you run
(`./interllm add-project PATH` or `./interllm pick-project` for a native folder dialog). It validates the directory, shows you what it found, asks you to confirm, and then:
  1. registers the directory as a publisher SOURCE (the only component that can ever write it back),
  2. creates the sanitized IMPORT the agent works on (no secrets, VCS data, links, oversize files),
  3. binds the source to this exact directory (path+device+inode) for your approval tool,
  4. registers the import as a project in the application database.
The authorization is scoped to exactly this directory; the browser/API/model never supply or learn a path."""
from __future__ import annotations

import os
import re
import stat
import subprocess
from pathlib import Path

from . import protected, snapshots
from .config import Limits
from .safefs import SKIP_DIRS

SYSTEM_DIRS = ("/", "/bin", "/boot", "/dev", "/etc", "/lib", "/lib32", "/lib64", "/proc", "/root", "/run", "/sbin", "/srv", "/sys", "/tmp", "/usr", "/var", "/opt", "/mnt", "/media", "/home", "/snap", "/nix")
HOME_CONFIG = (".ssh", ".aws", ".gnupg", ".kube", ".azure", ".docker", ".config", ".local", ".cache", ".mozilla", ".thunderbird", ".password-store", ".pki", ".var", ".npm", ".cargo", ".rustup", ".gradle", ".m2", ".terraform.d", "snap")
LANGS = {".py": "Python", ".js": "JavaScript", ".jsx": "JavaScript", ".ts": "TypeScript", ".tsx": "TypeScript", ".html": "HTML", ".css": "CSS", ".scss": "CSS", ".md": "Markdown", ".json": "JSON",
         ".yaml": "YAML", ".yml": "YAML", ".toml": "TOML", ".sh": "Shell", ".go": "Go", ".rs": "Rust", ".java": "Java", ".c": "C", ".h": "C", ".cpp": "C++", ".hpp": "C++", ".rb": "Ruby", ".php": "PHP",
         ".sql": "SQL", ".txt": "Text", ".cfg": "Config", ".ini": "Config"}
SAFE_GIT_SECTIONS = {"core": {"repositoryformatversion", "filemode", "bare", "logallrefupdates", "ignorecase", "precomposeunicode", "symlinks", "autocrlf", "eol", "sparsecheckout", "untrackedcache"},
                     "remote": None, "branch": None, "user": {"name", "email"}, "submodule": None, "gc": None, "pull": None, "push": None, "init": None, "fetch": None, "advice": None, "lfs": None}
NAME_RX = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,62}$")


class Refused(ValueError): ...


def user_home() -> str:
    """The person's real home directory (services run with a private HOME, so the CLI passes the real one explicitly)."""
    return os.environ.get("INTERLLM_USER_HOME") or str(Path.home())


def _is_within(child: str, parent: str) -> bool:
    return child == parent or child.startswith(parent.rstrip("/") + "/")


def validate(path: str, *, home: str | None = None, forbidden: tuple[str, ...] = (), limits: Limits | None = None) -> dict:
    """Canonical, ownership, location and size checks. Raises Refused with a human-readable reason; returns facts about the directory."""
    if not path or "\x00" in path: raise Refused("empty or invalid path")
    home = os.path.realpath(home or user_home()); raw = os.path.abspath(os.path.expanduser(path))
    try: st = os.lstat(raw)
    except OSError as e: raise Refused(f"cannot read that path: {e.strerror}")
    if stat.S_ISLNK(st.st_mode): raise Refused("that path is a symbolic link; choose the real directory")
    real = os.path.realpath(raw)
    try: rst = os.stat(real)
    except OSError as e: raise Refused(f"cannot read that path: {e.strerror}")
    if not stat.S_ISDIR(rst.st_mode): raise Refused("not a directory")
    if rst.st_uid != os.geteuid(): raise Refused("the directory is not owned by you")
    if real in SYSTEM_DIRS or any(real == d or _is_within(real, d) for d in ("/etc", "/usr", "/bin", "/sbin", "/lib", "/lib64", "/boot", "/dev", "/proc", "/sys", "/run", "/root", "/var")): raise Refused("system directories cannot be projects")
    if real == home: raise Refused("your entire home directory cannot be a project; choose a project folder inside it")
    if _is_within(home, real): raise Refused("that directory contains your home directory; choose a project folder inside it")
    rel_home = os.path.relpath(real, home) if _is_within(real, home) else None
    if rel_home is not None:
        first = rel_home.split("/")[0]
        if first in HOME_CONFIG or protected.is_protected(rel_home + "/"): raise Refused(f"{first} holds credentials or application data and cannot be a project")
        if protected.is_protected(rel_home): raise Refused(f"{rel_home} is protected")
    for f in forbidden:
        if f and (_is_within(real, os.path.realpath(f)) or _is_within(os.path.realpath(f), real)): raise Refused("that directory overlaps InterLLM's own runtime or data and cannot be a project")
    if protected.is_protected(os.path.basename(real) + "/"): raise Refused("protected directory name")
    lim = limits or Limits()
    try: manifest, skipped, total = snapshots.scan_tree(Path(real), lim)
    except Exception as e: raise Refused(f"too large or not scannable: {e}")
    if not manifest: raise Refused("the directory contains no importable text files")
    langs: dict[str, int] = {}
    dirs = 0
    for dp, dn, _ in os.walk(real, followlinks=False):
        dn[:] = [d for d in dn if d not in SKIP_DIRS and not os.path.islink(os.path.join(dp, d))]; dirs += len(dn)
    for rel in manifest:
        lang = LANGS.get(os.path.splitext(rel)[1].lower())
        if lang: langs[lang] = langs.get(lang, 0) + 1
    prot = [x for x in skipped if "protected" in x["reason"] or "secret" in x["reason"] or "credential" in x["reason"]]
    return {"path": real, "name_suggestion": re.sub(r"[^A-Za-z0-9_.-]", "-", os.path.basename(real)).strip("-.") or "project", "files": len(manifest), "directories": dirs, "bytes": total,
            "languages": dict(sorted(langs.items(), key=lambda kv: -kv[1])), "primary_language": max(langs, key=langs.get) if langs else None,
            "excluded_protected": len(prot), "excluded_other": len(skipped) - len(prot), "git": git_summary(Path(real)), "mtime": int(max((os.lstat(os.path.join(real, r)).st_mtime for r in manifest), default=0))}


def _config_is_plain(cfg: str) -> str | None:
    """None if a repository's local git config only contains inert settings; otherwise a reason. Filter/diff/hook/alias/include entries can make git run programs."""
    section = None
    for raw in cfg.splitlines():
        line = raw.strip()
        if not line or line[0] in "#;": continue
        m = re.match(r"^\[\s*([A-Za-z0-9.-]+)(?:\s+\"[^\"]*\")?\s*\]$", line)
        if m: section = m.group(1).lower();
        elif section is None: return "malformed config"
        if m:
            if section not in SAFE_GIT_SECTIONS: return f"section [{section}]"
            continue
        key = re.split(r"[=\s]", line, maxsplit=1)[0].lower(); allowed = SAFE_GIT_SECTIONS[section]
        if allowed is not None and key not in allowed: return f"setting {section}.{key}"
        if key in ("sshcommand", "pager", "editor", "hookspath", "fsmonitor", "askpass", "gitproxy", "textconv", "cmd", "command", "program"): return f"setting {section}.{key}"
    return None


def git_summary(root: Path) -> dict:
    """Read-only git facts. Git is run with a scrubbed environment and the repository's own config is parsed FIRST: if it defines anything that could execute a program
    (filter drivers, hooks path, fsmonitor, aliases, includes ...), git is NOT run at all and the repository is reported as 'git inspection skipped'."""
    g = root / ".git"
    try: gst = os.lstat(g)
    except OSError: return {"is_git": False}
    if stat.S_ISLNK(gst.st_mode) or not stat.S_ISDIR(gst.st_mode): return {"is_git": True, "inspection": "skipped: .git is not a plain directory"}
    try: cfg = (g / "config").read_text()
    except OSError: cfg = ""
    why = _config_is_plain(cfg)
    if why: return {"is_git": True, "inspection": f"skipped: the repository configuration contains {why}"}
    try: head = (g / "HEAD").read_text().strip()
    except OSError: head = ""
    m = re.match(r"^ref: refs/heads/(.+)$", head); branch = m.group(1) if m else ("(detached)" if re.fullmatch(r"[0-9a-f]{40}", head) else None)
    env = {"PATH": "/usr/bin:/bin", "HOME": "/nonexistent", "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_TERMINAL_PROMPT": "0", "GIT_OPTIONAL_LOCKS": "0", "GIT_ATTR_NOSYSTEM": "1", "LC_ALL": "C"}
    base = ["/usr/bin/git", "--no-optional-locks", "-c", "core.fsmonitor=false", "-c", "core.hooksPath=/dev/null", "-c", "core.pager=cat", "-c", "protocol.allow=never", "-c", "diff.external=", "-c", f"safe.directory={root}", "-C", str(root)]
    def git(*a):
        try: r = subprocess.run([*base, *a], capture_output=True, text=True, timeout=20, env=env, stdin=subprocess.DEVNULL); return r.stdout if r.returncode == 0 else None
        except (OSError, subprocess.TimeoutExpired): return None
    out = {"is_git": True, "branch": branch, "inspection": "ok"}
    sha = git("rev-parse", "--short=12", "HEAD"); out["head"] = sha.strip() if sha else None
    st = git("status", "--porcelain=v1", "-z", "--untracked-files=normal")
    if st is None: out["inspection"] = "git status unavailable"; return out
    ents = [e for e in st.split("\0") if e]; out["uncommitted"] = len(ents); out["clean"] = not ents
    return out


def check_name(name: str) -> str:
    if not NAME_RX.fullmatch(name or ""): raise Refused("project name: 1-63 characters, letters/digits/'_'/'.'/'-', starting with a letter or digit")
    return name


def pick_folder(*, run=subprocess.run, which=None) -> str | None:
    """Native folder dialog on THIS computer (zenity or kdialog), launched by you in your own session. The browser never sees or supplies a path."""
    import shutil
    which = which or (lambda n: shutil.which(n, path="/usr/bin:/bin"))
    for tool, cmd in (("zenity", ["--file-selection", "--directory", "--title=Choose a project folder for InterLLM"]), ("kdialog", ["--getexistingdirectory", user_home(), "--title", "Choose a project folder for InterLLM"])):
        exe = which(tool)
        if not exe: continue
        if not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")): raise Refused("no graphical session is available for a folder dialog; use `./interllm add-project PATH`")
        r = run([exe, *cmd], capture_output=True, text=True, stdin=subprocess.DEVNULL, env={k: v for k, v in os.environ.items() if k in ("DISPLAY", "WAYLAND_DISPLAY", "XDG_RUNTIME_DIR", "DBUS_SESSION_BUS_ADDRESS", "HOME", "PATH", "XAUTHORITY", "LANG")})
        path = r.stdout.removesuffix("\n")
        if any(ord(c) < 32 for c in path): raise Refused("control character in path")
        if r.returncode != 0 or not path: return None                     # cancelled
        return path
    raise Refused("no folder-dialog tool (zenity or kdialog) is installed; use `./interllm add-project PATH`")

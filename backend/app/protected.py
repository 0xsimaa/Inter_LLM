"""ONE file-access policy shared by every component (publisher import, snapshots, workspace tools, file explorer, model context, task events, reports, exports).

Two independent layers, both fail-closed:
  1. NAME policy   - a path is protected by its directory components or file name (credential stores, key material, VCS metadata, browser profiles, runtime data).
  2. CONTENT policy - a file whose text contains key material or a recognisable credential is protected even when its name looks harmless; secret-looking strings
                      are replaced by a marker whenever text is shown, logged, reported or exported (`redact`).
Operators can add exclusions with AGENT_EXTRA_PROTECTED (comma-separated glob patterns matched against the project-relative path) or per project; the built-in
rules can never be switched off by configuration, by a prompt, or by repository content."""
from __future__ import annotations

import fnmatch
import os
import re

PROTECTED_DIRS = {
    ".git", ".hg", ".svn",                                   # VCS metadata (hooks/config can carry commands and credentials)
    ".ssh", ".aws", ".gnupg", ".kube", ".azure", ".gcloud", ".password-store", ".terraform.d",
    ".mozilla", ".thunderbird", ".interllm", ".interllm-approver",
}
PROTECTED_DIR_SEQUENCES = ("config/gcloud", ".config/gcloud", ".config/google-chrome", ".config/chromium", ".config/BraveSoftware", ".config/Code/User/globalStorage",
                           "Library/Keychains", "AppData/Roaming/Microsoft/Credentials")
PROTECTED_FILES_EXACT = {                                    # lower-case base names
    ".netrc", "_netrc", ".npmrc", ".pypirc", ".pgpass", ".my.cnf", ".git-credentials", ".htpasswd", "credentials", "credentials.json", "credentials.yaml", "credentials.yml",
    "secrets.json", "secrets.yaml", "secrets.yml", "service-account.json", "service_account.json", "client_secret.json", "token.json", "tokens.json", "auth.json",
    "id_rsa", "id_dsa", "id_ecdsa", "id_ed25519", "authorized_keys", "known_hosts", "approvers.json", "publisher.key", "ipc.token", "runner.env",
    "logins.json", "key3.db", "key4.db", "cookies", "cookies.sqlite", "login data", "web data", "places.sqlite", "history",
    "terraform.tfstate", "terraform.tfstate.backup", ".dockercfg",
}
PROTECTED_SUFFIXES = (".pem", ".key", ".p12", ".pfx", ".jks", ".keystore", ".kdbx", ".kdb", ".psafe3", ".gpg", ".asc", ".token", ".testkey", ".ppk", ".tfvars",
                      ".sqlite", ".sqlite3", ".db", ".db-wal", ".db-shm", ".gguf", ".safetensors")
ENV_FILE = re.compile(r"^\.env(\..+)?$", re.I)               # .env, .env.local, .env.production ...  (.env.example stays visible: it is a template by convention)
ENV_TEMPLATES = (".example", ".sample", ".template", ".dist")
DOCKER_CONFIG = re.compile(r"(^|/)\.docker/config\.json$")

SECRET_CONTENT = [
    ("private key block", re.compile(r"-----BEGIN (?:[A-Z0-9]+ )*PRIVATE KEY(?: BLOCK)?-----")),
    ("aws access key id", re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b")),
    ("github token", re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{30,}\b|\bgithub_pat_[A-Za-z0-9_]{40,}\b")),
    ("slack token", re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}\b")),
    ("provider api key", re.compile(r"\b(?:sk-ant-|sk-proj-|sk_live_|rk_live_|AIza)[A-Za-z0-9_\-]{20,}\b")),
    ("bearer/jwt", re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\b")),
    ("assigned credential", re.compile(r"(?i)\b(?:password|passwd|secret|api[_-]?key|access[_-]?token|auth[_-]?token|private[_-]?key)\b\s*[:=]\s*['\"][^'\"\s]{12,}['\"]")),
    ("url credentials", re.compile(r"\b[a-z][a-z0-9+.-]*://[^/\s:@]+:[^/\s:@]{3,}@[^/\s]+")),
]
MARKER = "[REDACTED:{}]"


def _extra() -> list[str]:
    return [p.strip() for p in os.environ.get("AGENT_EXTRA_PROTECTED", "").split(",") if p.strip()]


def path_reason(rel: str, extra: list[str] | tuple = ()) -> str | None:
    """Why a project-relative POSIX path is protected, or None. Pure string logic, no I/O. Case-insensitive on purpose (case-folding file systems)."""
    low = rel.replace("\\", "/").lower().strip("/")
    parts = [p for p in low.split("/") if p not in ("", ".")]
    if not parts: return None
    for d in parts[:-1] + ([parts[-1]] if low.endswith("/") else []):
        if d in PROTECTED_DIRS: return f"protected directory {d}"
    joined = "/".join(parts)
    for seq in PROTECTED_DIR_SEQUENCES:
        if f"/{seq.lower()}/" in f"/{joined}/": return f"protected location {seq}"
    base = parts[-1]
    if base in PROTECTED_DIRS: return f"protected directory {base}"
    if DOCKER_CONFIG.search(joined): return "docker credential store"
    if base in PROTECTED_FILES_EXACT: return f"credential file {base}"
    if ENV_FILE.match(base) and not base.endswith(ENV_TEMPLATES): return "environment file"
    if base.endswith(PROTECTED_SUFFIXES): return f"protected file type {os.path.splitext(base)[1]}"
    if base.startswith(("id_rsa", "id_ed25519", "id_ecdsa", "id_dsa")) and not base.endswith(".pub"): return "ssh private key name"
    for pat in list(extra) + _extra():
        if fnmatch.fnmatchcase(joined, pat.lower()) or fnmatch.fnmatchcase(base, pat.lower()): return f"operator exclusion {pat}"
    return None


def is_protected(rel: str, extra: list[str] | tuple = ()) -> bool:
    return path_reason(rel, extra) is not None


def content_reason(text: str) -> str | None:
    """A file with credentials inside is protected whatever its name is. Only the FIRST finding is reported and the matched text is never returned."""
    for name, rx in SECRET_CONTENT:
        if rx.search(text): return name
    return None


def data_reason(data: bytes) -> str | None:
    try: text = data.decode("utf-8", "ignore")
    except Exception: return None
    return content_reason(text)


def redact(text: str) -> str:
    """Replace credential-looking substrings (used on events, audit detail, reports and exports; idempotent)."""
    if not text: return text
    out = text
    for name, rx in SECRET_CONTENT:
        if name == "assigned credential": out = rx.sub(lambda m: re.sub(r"(['\"])[^'\"\s]{12,}(['\"])", r"\1" + MARKER.format(name) + r"\2", m.group(0)), out)
        elif name == "url credentials": out = rx.sub(lambda m: re.sub(r"//[^/\s:@]+:[^/\s:@]{3,}@", "//" + MARKER.format(name) + "@", m.group(0)), out)
        elif name == "private key block":
            out = re.sub(r"-----BEGIN (?:[A-Z0-9]+ )*PRIVATE KEY(?: BLOCK)?-----.*?(?:-----END (?:[A-Z0-9]+ )*PRIVATE KEY(?: BLOCK)?-----|\Z)", MARKER.format(name), out, flags=re.S)
        else: out = rx.sub(MARKER.format(name), out)
    return out


def redact_obj(o):
    """Recursive redaction of JSON-like data (dict keys are kept, string values are scrubbed, secret-named keys are blanked)."""
    if isinstance(o, str): return redact(o)
    if isinstance(o, list): return [redact_obj(x) for x in o]
    if isinstance(o, dict):
        return {k: (MARKER.format("secret field") if isinstance(k, str) and re.fullmatch(r"(?i)(password|passwd|secret|token|api_?key|private_?key|csrf)", k) and isinstance(v, str) else redact_obj(v)) for k, v in o.items()}
    return o

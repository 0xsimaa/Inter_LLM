"""Model inventory, selection and removal. Names come only from the pinned catalogue or from
GGUF files that are physically present in the private models directory; no request can name a path."""
from __future__ import annotations

import json
import os
import re
from pathlib import Path

from . import hardware

NAME = re.compile(r"[A-Za-z0-9._-]{1,80}")


class ModelError(Exception):
    pass


def _catalogue(repo_root: Path) -> dict:
    return json.loads((repo_root / "scripts/model/models.json").read_text())


def _is_gguf(p: Path) -> bool:
    try:
        with p.open("rb") as f: return f.read(4) == b"GGUF"
    except OSError:
        return False


def inventory(data_dir: Path, repo_root: Path, hw: dict | None = None) -> dict:
    hw = hw or hardware.detect(data_dir)
    cat = _catalogue(repo_root); mdir = Path(data_dir) / "models"
    present = {p.name: p for p in mdir.glob("*.gguf") if p.is_file() and not p.is_symlink()} if mdir.is_dir() else {}
    selected = selection(data_dir, cat)
    out, known_files = [], set()
    for key, m in cat["models"].items():
        known_files.add(m["file"]); p = present.get(m["file"])
        need = m.get("min_available_mib", 0)
        out.append({"id": key, "file": m["file"], "size_bytes": m["size"], "quant": "Q4_K_M", "license": m["license"],
                    "license_ack_required": bool(m.get("license_ack_required")), "source": "catalogue",
                    "installed": bool(p), "verified": bool(p and p.stat().st_size == m["size"]),
                    "selected": key == selected, "min_available_mib": need,
                    "fits_now": (hw.get("ram_available_mib") or 0) >= need})
    for fname, p in sorted(present.items()):
        if fname in known_files: continue
        out.append({"id": "local:" + fname, "file": fname, "size_bytes": p.stat().st_size, "quant": None, "license": "unknown",
                    "source": "user-provided", "installed": True, "verified": False, "selected": selected == "local:" + fname,
                    "gguf_header": _is_gguf(p), "fits_now": (hw.get("ram_available_mib") or 0) >= p.stat().st_size // 2**20 * 2})
    return {"selected": selected, "models": out, "recommendation": hardware.recommend(hw)}


def selection(data_dir: Path, cat: dict) -> str:
    try: return json.loads((Path(data_dir) / "model-selection.json").read_text())["id"]
    except (OSError, ValueError, KeyError): return cat["default"]


def select(data_dir: Path, repo_root: Path, ident: str) -> dict:
    inv = inventory(data_dir, repo_root)
    m = next((x for x in inv["models"] if x["id"] == ident), None)
    if not m: raise ModelError("unknown model")
    if not m["installed"]: raise ModelError("model is not installed")
    if m["source"] == "user-provided" and not m.get("gguf_header"): raise ModelError("file is not a GGUF model")
    tmp = Path(data_dir) / ".model-selection.tmp"
    tmp.write_text(json.dumps({"id": ident})); os.chmod(tmp, 0o600); os.replace(tmp, Path(data_dir) / "model-selection.json")
    return m


def remove(data_dir: Path, repo_root: Path, ident: str) -> None:
    inv = inventory(data_dir, repo_root)
    m = next((x for x in inv["models"] if x["id"] == ident), None)
    if not m or not m["installed"]: raise ModelError("model is not installed")
    if m["selected"]: raise ModelError("cannot remove the selected model; select another first")
    if not NAME.fullmatch(m["file"]): raise ModelError("unsafe file name")
    p = Path(data_dir) / "models" / m["file"]
    if p.is_symlink() or not p.is_file(): raise ModelError("not a regular file")
    p.unlink()

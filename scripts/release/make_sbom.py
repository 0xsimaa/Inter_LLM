#!/usr/bin/env python3 -I
"""Deterministic CycloneDX 1.5 SBOM built from the repository's own lock files (stdlib only; no network).
Python runtime / development and npm runtime / development dependencies are tagged separately. Usage: make_sbom.py OUT.json"""
import json, re, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def pylock(path: Path, scope: str):
    text = path.read_text().replace("\\\n", " ")
    for line in text.splitlines():
        m = re.match(r"^([A-Za-z0-9_.-]+)==([^\s;]+)", line.strip())
        if m:
            hs = re.findall(r"--hash=sha256:([0-9a-f]{64})", line)
            yield {"type": "library", "name": m.group(1).lower(), "version": m.group(2), "scope": scope, "purl": f"pkg:pypi/{m.group(1).lower()}@{m.group(2)}",
                   "hashes": [{"alg": "SHA-256", "content": h} for h in hs[:1]], "properties": [{"name": "interllm:ecosystem", "value": "python"}, {"name": "interllm:hash-count", "value": str(len(hs))}]}


def nplock(path: Path):
    for key, v in json.loads(path.read_text())["packages"].items():
        if not key: continue
        name = key.split("node_modules/")[-1]
        dev = bool(v.get("dev") or v.get("devOptional"))
        yield {"type": "library", "name": name, "version": v.get("version", ""), "scope": "optional" if dev else "required", "purl": f"pkg:npm/{name}@{v.get('version', '')}",
               "hashes": [], "properties": [{"name": "interllm:ecosystem", "value": "npm"}, {"name": "interllm:development", "value": str(dev).lower()}, {"name": "interllm:integrity", "value": v.get("integrity", "")}]}


def main(out):
    runtime = {c["purl"]: c for c in pylock(ROOT / "backend/requirements.runtime.lock", "required")}
    for c in pylock(ROOT / "backend/requirements.lock", "optional"):
        if c["purl"] not in runtime:
            c["properties"].append({"name": "interllm:development", "value": "true"}); runtime[c["purl"]] = c
    comps = list(runtime.values()) + list(nplock(ROOT / "frontend/package-lock.json"))
    comps.sort(key=lambda c: (c["purl"]))
    for c in comps: c["bom-ref"] = c["purl"]
    version = (ROOT / "VERSION").read_text().strip()
    doc = {"bomFormat": "CycloneDX", "specVersion": "1.5", "version": 1,
           "metadata": {"component": {"type": "application", "name": "interllm", "version": version, "bom-ref": "interllm"}, "tools": {"components": [{"type": "application", "name": "scripts/release/make_sbom.py"}]}},
           "components": comps}
    Path(out).write_text(json.dumps(doc, indent=1, sort_keys=True) + "\n")
    print(f"{len(comps)} components ({sum(c['scope']=='required' for c in comps)} required, {sum(c['scope']=='optional' for c in comps)} development) -> {out}")


if __name__ == "__main__":
    if len(sys.argv) != 2: sys.exit(__doc__)
    main(sys.argv[1])

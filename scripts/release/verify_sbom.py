#!/usr/bin/env python3 -I
"""Cross-checks an SBOM (make_sbom.py output) against INDEPENDENT sources, so it is not merely checked against the files that produced it:
  * every runtime lock pin vs the versions actually installed in a virtualenv (`pip list`-equivalent via importlib.metadata of that interpreter)
  * every npm lock entry vs the package.json files inside node_modules (when node_modules exists)
  * every lock entry carries a SHA-256 / integrity value
Usage: verify_sbom.py SBOM.json VENV_PYTHON [FRONTEND_DIR]    Exit 0 only when no discrepancy. Reads only; installs nothing."""
import json, subprocess, sys
from pathlib import Path


def installed(py):
    out = subprocess.run([py, "-I", "-B", "-c", "import importlib.metadata as m,json;print(json.dumps({d.metadata['Name'].lower().replace('_','-'):d.version for d in m.distributions()}))"], capture_output=True, text=True, check=True).stdout
    return json.loads(out)


def main(a):
    if len(a) < 2: sys.exit(__doc__)
    sbom = json.loads(Path(a[0]).read_text()); comps = sbom["components"]; bad = []
    py = [c for c in comps if c["purl"].startswith("pkg:pypi/")]
    have = installed(a[1])
    norm = lambda n: n.lower().replace("_", "-")
    req = [c for c in py if c["scope"] == "required"]
    for c in req:
        v = have.get(norm(c["name"]))
        if v is None: bad.append(f"runtime pin {c['name']}=={c['version']} is not installed in the checked environment")
        elif v != c["version"]: bad.append(f"version mismatch {c['name']}: SBOM {c['version']} vs installed {v}")
    for c in py:
        if not c.get("hashes"): bad.append(f"python component without a hash: {c['name']}")
    n_npm = 0
    if len(a) > 2:
        nm = Path(a[2]) / "node_modules"
        for c in (x for x in comps if x["purl"].startswith("pkg:npm/")):
            n_npm += 1
            pj = nm / c["name"] / "package.json"
            if nm.is_dir() and pj.is_file():
                v = json.loads(pj.read_text()).get("version")
                if v != c["version"]: bad.append(f"npm mismatch {c['name']}: SBOM {c['version']} vs node_modules {v}")
            elif nm.is_dir() and c["scope"] == "required": bad.append(f"npm runtime package missing from node_modules: {c['name']}")
            integ = next((p["value"] for p in c.get("properties", []) if p["name"] == "interllm:integrity"), "")
            if not integ.startswith("sha512-"): bad.append(f"npm component without a sha512 integrity value: {c['name']}")
    extra = sorted(set(have) - {norm(c["name"]) for c in py})
    print(f"python: {len(req)} runtime pins checked against {len(have)} installed distributions; npm components: {n_npm}; installed but not in SBOM (tooling/dev, informational): {len(extra)}")
    for b in bad: print("DISCREPANCY:", b)
    print("SBOM cross-check:", "FAILED" if bad else "OK"); return 1 if bad else 0


if __name__ == "__main__": sys.exit(main(sys.argv[1:]))

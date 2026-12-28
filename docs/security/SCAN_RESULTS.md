# Security scan results (0.7.0-beta)

This page keeps two things apart:

1. **Re-run on this build:** scans that were run on the release commit (the commit that contains this file). Only this part is a claim about this build.
2. **Not re-run on this build:** scans whose results were recorded earlier and that were **not repeated** on this build. They are history, not evidence about it.

"No findings" is not a claim that the software is free of vulnerabilities. Dependency advisories are published every day, so re-run the dependency audits before you rely on them.

## Re-run on this build

Run on 2026-12-28 on one Arch Linux machine with Python 3.14.10 (the Python tools were installed with `pip` into a separate environment) and Node.js 26.15.1 with npm 12.2.3. Commands are under [Commands](#commands).

| Scan | Tool and version | Scope | Result |
|---|---|---|---|
| Python lint (syntax errors, undefined names, unused imports and variables) | ruff 0.17.8 `--select E9,F63,F7,F82,F401,F841` | `backend`, `scripts`, `eval`, `frontend/e2e` | **no findings** |
| Python security linter | bandit 1.9.4 | 69 files of application and tooling code (`backend/app`, `backend/publisher`, `backend/runner`, `scripts`) | **0 high, 11 medium, 66 low**; 2 further medium findings are suppressed by `# nosec` annotations that state their reason. All are triaged below |
| Python dependency advisories | pip-audit 2.10.1 (`--no-deps --disable-pip`) | `backend/requirements.runtime.lock` (20 runtime pins) and `backend/requirements.lock` (25 pins: runtime and development) | **no known vulnerabilities** in either |
| npm dependency advisories | `npm audit` (npm 12.2.3) after `npm ci --ignore-scripts` | `frontend/package-lock.json` (119 packages), full tree and `--omit=dev` | **0 vulnerabilities** in both |
| Secret scan (project scanner) | `scripts/release/scan_secrets.py` | all 218 files of this commit | **0 findings** (a short allow-list covers synthetic test fixtures) |
| Release audit (project scanner) | `scripts/security/audit_release.py` | the files of this commit and the local git objects | no private keys, certificates, cloud keys, provider tokens or bearer/JWT strings. It also lists 46 heuristic indicators (distinct file and category, in 39 files) and exits non-zero while any remain; every one was reviewed by hand (see below) |
| Shell scripts | ShellCheck 0.12.0, severity `style` | `install.sh`, `scripts/run_local.sh`, `scripts/run_model.sh`, `scripts/model/build_llama.sh` | **no findings** |
| Risky constructs in source | `git grep` (command below), plus a Python `ast` walk of the same files | `backend/app`, `backend/publisher`, `backend/runner`, `scripts` (69 Python files; tests excluded) | no `shell=True`, `eval`, `exec`, `os.system`, `os.popen`, `pickle`, `marshal` or `yaml.load`. The only SHA-1 is in `backend/app/mfa.py` (see below) |
| SBOM | `scripts/release/make_sbom.py`, cross-checked with `scripts/release/verify_sbom.py` | 144 components (23 required, 121 development) | **consistent**: regenerating it gives a file identical to `docs/security/sbom.cdx.json`; the 20 Python runtime pins match a freshly installed hash-locked environment and the 119 npm entries match `node_modules` |
| Dockerfile lint | hadolint | **not applicable**: this commit contains no Dockerfile or Containerfile (checked with `git ls-files`) | n/a |

## Not re-run on this build

| Scan | Status | Why | Earlier result (not evidence about this build) |
|---|---|---|---|
| Secret scan with gitleaks 8.30.1 (`detect --no-git`, redacted) | NOT RE-RUN ON THIS BUILD | gitleaks is not installed on the machine used for this build, and nothing was installed for this check | no leaks found in the whole tree (about 1.2 MB at that time) |
| Filesystem scan with Trivy 0.77.0 (vulnerabilities, secrets and misconfiguration, HIGH and CRITICAL) | NOT RE-RUN ON THIS BUILD | Trivy is not installed on the machine used for this build, and nothing was installed for this check | 0 findings in the whole tree (the npm lockfile was scanned; Python lock files are covered by pip-audit) |
| Licence inventory | NOT RE-RUN ON THIS BUILD | not repeated; see [THIRD_PARTY_NOTICES.md](../../THIRD_PARTY_NOTICES.md) | no GPL/AGPL runtime dependency found; one CC-BY-4.0 data package at build time |

## Bandit triage (11 medium and 2 annotated; 66 low)

All of this was read against the source on this build. Sites are given as `file:line`.

- **B108 "hardcoded /tmp" (7 medium).** `backend/app/localproject.py:22` lists `/tmp` among the system directories a project may **not** be imported from; `scripts/model_sandbox.py:52` and `:54` (3 findings) are `--tmpfs /tmp`, `HOME=/tmp` and `LLAMA_CACHE=/tmp/cache` **inside** the bubblewrap sandbox; `backend/runner/executor.py:298` is a `--tmpfs /tmp` option inside the execution sandbox (project execution is disabled in this release); `scripts/bench/self_edit_check.py:54` (2 findings on one line) is the `TMPDIR` default of a development benchmark script. `scripts/bench` is not copied into the installed runtime (the installer copies `scripts/local`, `scripts/model`, `backend/app`, `backend/publisher` and `backend/runner` and a few single files).
- **B103 "permissive chmod" (4 medium).** `scripts/install/install.py:202` and `:203` set `0o555` to make the installed runtime read-only on purpose. `backend/publisher/server.py:32` and `backend/runner/server.py:69` set `0o660` on a Unix socket after binding it under a restrictive umask (`0o117`). Reading the source, both servers drop a connection unless its peer UID (`SO_PEERCRED`) is the API's, and then require a token-based mutual handshake; the publisher's socket sits in the launcher's `0700` run directory. The runner belongs to the project-execution feature, which is disabled in this release.
- **Annotated in the code (2 medium, suppressed by `# nosec` with the reason on the same line).** B608 at `backend/app/orchestrator.py:107`: the SQL text is built only from column names that are checked against `[a-z_][a-z0-9_]*` on the lines above, and every value is a bound parameter. B310 at `scripts/model/install_model.py:23`: the model URL must start with `https://`, the download is capped at the pinned size, and its SHA-256 is verified before the file is moved into place. Running bandit with `--ignore-nosec` shows exactly these two additional findings and no others.
- **Low (66).** `subprocess` use without `shell=True` (B404 15, B603 30, B607 12; no call in the scanned files uses `shell=True`); `try/except/pass` (B110, 6) and `try/except/continue` (B112, 1), which are best-effort cleanup or error handling around `kill()`, `close()`, a cancel request and a failure-state update; one `os.execv` of bubblewrap without a shell (B606, `scripts/model_sandbox.py:70`); and one B105 "hardcoded password string" in `scripts/bench/acceptance_api.py:83`, which is a deliberately wrong literal password used to check that a login is **refused** (a test input, not a credential).
- **SHA-1.** The only use is HMAC-SHA1 in `backend/app/mfa.py`, the standard construction for RFC 6238 TOTP in the disabled, unsupported remote profile.

## Release audit indicators (46, all reviewed)

Counted in a clean checkout of this commit. (The script also reads gitignored files and local git objects, so a working copy that contains a release folder or older local commits reports more.)

- **18 in 11 test files:** synthetic fixtures such as dummy passwords for login-refusal and redaction tests, the public RFC 6238 test key, inputs that the SSRF guard must reject, a systemd unit name and fake scanner inputs.
- **15 in 15 code and documentation files:** variables, parameters or labels named like "password" or "token" whose values come from the environment, `getpass`, an API response (a CSRF token) or a parameter, or plain documentation text. None contains a literal secret.
- **12 screenshots:** flagged only because they are binary; each was viewed and shows the demo account and generic sample projects.
- **1 in the SBOM:** the `@` signs inside its package identifiers (`pkg:` URLs), which look like e-mail addresses to the heuristic.

## What these scans do not cover
Logic flaws, the model's behaviour, the safety of your own project, vulnerabilities published after the scan date, and anything running on your computer outside InterLLM. See [SECURITY.md](../../SECURITY.md) and [docs/THREAT_MODEL.md](../THREAT_MODEL.md).

## Commands
Run from the repository root; install the Python tools in a separate environment.

```sh
pip install ruff==0.17.8 bandit==1.9.4 pip-audit==2.10.1
ruff check backend scripts eval frontend/e2e --select E9,F63,F7,F82,F401,F841
bandit -q -r backend/app backend/publisher backend/runner scripts                  # add --ignore-nosec to see the 2 annotated findings
pip-audit -r backend/requirements.runtime.lock --no-deps --disable-pip
pip-audit -r backend/requirements.lock --no-deps --disable-pip
(cd frontend && npm ci --ignore-scripts && npm audit && npm audit --omit=dev)
shellcheck -S style install.sh scripts/model/build_llama.sh scripts/run_local.sh scripts/run_model.sh
python3 -I -B scripts/release/scan_secrets.py
python3 -B scripts/security/audit_release.py                                      # heuristic; exits 1 while indicators remain
git grep -n -I -P '(?<![\w.])(eval|exec)\(|shell\s*=\s*True|\bpickle\b|yaml\.load\(|os\.system\(|os\.popen\(' -- backend/app backend/publisher backend/runner scripts   # expect no output
python3 -I scripts/release/make_sbom.py "$(mktemp -d)/sbom.json"                  # compare with docs/security/sbom.cdx.json
git ls-files | grep -i -E 'dockerfile|containerfile'                               # expect no output
```

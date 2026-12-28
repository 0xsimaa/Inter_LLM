# Testing and verification (0.7.0-beta)

This page keeps two things apart:

1. **Verified on this build:** checks that were re-run on the release commit (the commit that contains this file). Only this part is a claim about this build.
2. **Earlier results, not re-run on this build:** results the maintainer recorded earlier on 2026-12-28, before the release commit existed. They were **not repeated** on this build, so they are history, not evidence about it. They include the **upgrade-in-place, uninstall and reinstall** runs, which were **not re-run on this build**.

Both parts were produced on one Arch Linux machine (4 cores / 8 threads, 15,761 MiB RAM, no GPU used). Numbers are measured, not estimated. Statuses: **VERIFIED**, **IMPLEMENTED BUT NOT LIVE VERIFIED**, **NOT APPLICABLE TO THIS RELEASE**, **NOT RE-RUN ON THIS BUILD**, **FAILED**.

## Verified on this build

Re-run on 2026-12-28 with Python 3.14.10 and 3.13.18, Node.js 26.15.1 and npm 12.2.3. Commands are under [Re-running](#re-running).

| Area | Status | Result |
|---|---|---|
| Backend unit and integration tests (`pytest backend/tests`; no model, network or administrator rights needed; dependencies installed from `backend/requirements.lock` with hash checking) | VERIFIED | **629 passed, 0 failed, 0 skipped** in a Git checkout on Python 3.14 and again on Python 3.13 (the version CI uses), with pytest's temporary directories on tmpfs. With them on ext4 (`--basetemp`), two tests (`test_isolation_report_is_honest` and `test_gateway_talks_to_the_model_only_through_the_unix_socket`) could not run, because they need a model-socket path of at most 100 characters and the ext4 location used here is longer; one more test is intermittent there (next row); every other test passed on both Python versions. 2 third-party deprecation warnings each time. In an extracted archive, which is not a Git repository, 37 repository-hygiene tests skip (592 passed, 37 skipped) |
| Intermittent test on ext4 (`test_analysis_without_changes_is_still_completed`) | FAILED (INTERMITTENT) | Run alone with pytest's temporary directories on ext4, it failed in 6 of 25 runs; on tmpfs it failed in 0 of 25. The test waits for the first of `FAILED`, `COMPLETED` or `AWAITING_APPROVAL`, and an analysis-only task passes through `AWAITING_APPROVAL` for an instant before `COMPLETED` (`backend/app/orchestrator.py` sets the two states back to back), so the test can catch the intermediate state. This is a race in the test, not a fault of the product, and it is **not fixed in this build** |
| Directory-replacement test (`test_re_adding_a_replaced_directory_repins_it_but_refresh_refuses`) | VERIFIED | The first CI run on GitHub, on an earlier build of this release, failed on this test: it deleted the project directory and re-created it, and on ext4 the new directory got the old inode number, so the device-and-inode pin saw no change and `refresh-project` did not refuse. Reproduced locally on ext4 before the fix (3 of 3 runs failed). The test now moves the old directory aside (`p.rename(home / "old")`) instead of deleting it, so its inode stays in use: passes 5 of 5 runs on ext4 and on tmpfs. The limit is real, not only a test problem; see [the threat model](docs/THREAT_MODEL.md) |
| Frontend: `npm ci --ignore-scripts`, `tsc --noEmit`, `vite build`, `npm audit` | VERIFIED | all passed (31 modules built); **0 vulnerabilities** (full tree and `--omit=dev`). Built on Node 26; CI uses Node 22, which was not run |
| Static analysis and dependency advisories | VERIFIED | `ruff` 0.17.8 (E9, F63, F7, F82, F401, F841 on `backend`, `scripts`, `eval` and `frontend/e2e`): no findings. `bandit` 1.9.4 on 69 files: **0 high, 11 medium, 66 low**, all triaged (the CI gate, `-lll`, reports nothing). `pip-audit` 2.10.1 on both lock files: no known vulnerabilities. ShellCheck 0.12.0 at `style` severity on the four shell scripts: no findings. Scope, triage and commands for each scan: [docs/security/SCAN_RESULTS.md](docs/security/SCAN_RESULTS.md) |
| Secret and personal-data checks | VERIFIED | `scripts/release/scan_secrets.py`: 218 files, **0 findings**. `scripts/security/audit_release.py`: no private keys, certificates, cloud keys, provider tokens or bearer/JWT strings. It also prints heuristic indicators (e-mail-like text, secret-like assignments, private addresses, binary files) and exits non-zero while any remain; the 46 it reports in a clean checkout were all reviewed by hand and are test fixtures, variable, parameter and label names, documentation text, `@` signs inside package identifiers in the SBOM, or the 12 screenshots (breakdown in [docs/security/SCAN_RESULTS.md](docs/security/SCAN_RESULTS.md)). No real personal data was found: the only personal name is the copyright holder's, in the licence statements (`LICENSE`, `README.md`, `RELEASE_NOTES.md`), and the only e-mail-like strings and home-like paths are synthetic test fixtures |
| Documentation links (`scripts/release/check_docs.py`) | VERIFIED | 32 Markdown files, **0 broken** relative links and anchors; the one HTML image reference resolves. External links were fetched once: every third-party documentation, badge and model-download URL answered HTTP 200. This repository's own page answered HTTP 200; its private vulnerability reporting link needs a GitHub login and was not followed |
| Screenshots (`docs/assets/screenshots`) | VERIFIED | 12 PNG files, all valid, all referenced from `README.md`, none with text or EXIF metadata; each was viewed and shows only the demo account and generic sample projects |
| SBOM | VERIFIED | 144 components (23 required, 121 development); regenerating it gives a file **identical** to `docs/security/sbom.cdx.json`; cross-check with `scripts/release/verify_sbom.py`: 20 Python runtime pins match the installed environment, 119 npm entries match `node_modules` |
| Release archives (tar.gz and zip) | VERIFIED | two independent builds are byte-identical; both archives contain exactly the committed 218 files (content equal to the committed blobs, the 11 executables keep their executable bit, fixed owner and timestamps, one top-level directory, no unsafe path); every line of `MANIFEST.sha256` matches. A fresh extract of the **tar.gz** installs with `./install.sh --yes --no-model --no-llama` (no model downloaded, llama.cpp not built) and `./interllm version` prints `0.7.0-beta`. The **zip** was checked for identical content but was not installed. The archives' hashes depend on this file, so they are published with the release (`SHA256SUMS`), not here |
| GitHub Actions workflow | IMPLEMENTED BUT NOT LIVE VERIFIED | `actionlint` 1.7.12 and ShellCheck 0.12.0 (`-S warning`, as CI runs it): no findings. Each action is pinned to the commit of an upstream release tag (`actions/checkout` v4.4.0, `actions/setup-node` v4.4.0, `actions/setup-python` v5.6.0). The commands of each job were run locally, apart from CI's own checkout and tool-setup steps (the install smoke test ran on Python 3.14, the frontend on Node 26). On GitHub the workflow has run once, on an earlier build of this release and **not on this build**: its frontend, shell and install-smoke jobs passed, and its backend job failed on the one test described above (1 failed, 624 passed, 4 skipped). The 4 skips match the four tests in `backend/tests/test_model_sandbox.py` that skip when unprivileged bubblewrap is not usable on the host; CI's log does not print skip reasons, so that match is inferred from the test code. **This build has not run on GitHub** |
| Shipped defaults | VERIFIED | creating the settings object with a clean environment gives: project execution disabled (no runner socket), remote profile off, accepted hosts `127.0.0.1`, `localhost` and `[::1]`. The launcher source starts the API on `127.0.0.1` only (read, not started). Nothing in the repository sets the variables that enable project execution or the remote profile |

## Earlier results, not re-run on this build

Recorded earlier on 2026-12-28, before the release commit existed. **None of these was repeated on this build.** They show what the maintainer observed on earlier builds and say nothing about this one.

| Area | Status | Result as recorded |
|---|---|---|
| **Upgrade in place, uninstall and reinstall** (uninstall keeps config, key, database, imports and models; 0 changes in kept files and in the project directories; reinstall reuses the model after a SHA-256 check, the same login and approval key still work, a signed approval and undo succeeded) | NOT RE-RUN ON THIS BUILD | recorded as passing earlier; **no log of these runs is published** |
| Real-browser acceptance (`frontend/e2e/local.mjs`), installed product, **real sandboxed model**, real approval key | NOT RE-RUN ON THIS BUILD | 28 of 28 passed on the final runtime of that earlier run; an earlier run on a slightly older runtime passed 27 of 28 (the failure is explained below) |
| Partial approval in a real browser (`frontend/e2e/partial.mjs`) | NOT RE-RUN ON THIS BUILD | all 10 checks passed (twice) |
| API-level acceptance with the real model on six project types (`scripts/bench/acceptance_api.py`) | NOT RE-RUN ON THIS BUILD | 47 of 48 checks on the final runtime of that earlier run and 48 of 49 before it; the one failure each time is the same model behaviour (explained below) and its retry passed 10 of 10 |
| Live security checks against a running installation (`scripts/bench/security_live_checks.py`) | NOT RE-RUN ON THIS BUILD | 41 of 41 checks passed plus logout revocation (one check, an unknown `/api` path returning the HTML page, failed on the first run and was fixed; see below) |
| Offline run (network namespace with loopback only) | NOT RE-RUN ON THIS BUILD | API, model, tasks, review and reject worked; **signing was not exercised** (see below) |
| Three install routes from the release files: a Git clone, the tar.gz and the zip, each into a path containing a space | NOT RE-RUN ON THIS BUILD | all three installed and produced the identical runtime digest; init, add-project, start, health, login, project listing and stop worked from the tar.gz and the zip. (On this build only the tar.gz install smoke test above was run) |
| Operational commands on the installed product: stop, start, restart, logout (session revoked server-side), `models list` and `select`, `backup` and `restore` (a deliberately added user disappeared again), `refresh-project`, `remove-project` | NOT RE-RUN ON THIS BUILD | all behaved as documented |
| Secret scan with gitleaks 8.30.1, filesystem scan with Trivy 0.77.0, and the licence inventory | NOT RE-RUN ON THIS BUILD | gitleaks and Trivy are not installed on the machine used for this build and nothing was installed for this check; the earlier results are recorded in [docs/security/SCAN_RESULTS.md](docs/security/SCAN_RESULTS.md) |

### What the acceptance runs covered
- **Project types** (each a disposable synthetic project registered in the installed product): a Python project, a JavaScript project, a documentation-only project, a plain directory without Git, a nested multi-file project and a disposable copy of InterLLM itself.
- **Per task:** the proposal changes exactly the expected files; the original is untouched while the proposal waits; a terminal-signed approval applies it; the content check passes; replaying the same approval is refused (HTTP 409); Markdown, JSON and HTML exports work; for the Python project, a signed undo restores the original byte for byte; for the documentation project, rejection leaves the original byte-identical.
- **Browser suite:** login errors, dashboard wording, every navigation item, model page, explorer with search (the protected `.env` is neither listed nor searchable), reject, signed approval through the UI, replay refusal, report exports and printable HTML with CSP, undo, a stale proposal refused after the original changed, cancelling a running task, responsive layouts (desktop, tablet, mobile), keyboard focus, logout.
- **The 9 console errors and 8 HTTP errors** reported by the browser suite are deliberate: 401 before sign-in and on a wrong password, 409 on replay and stale proposals, and a headless-browser navigation artefact.

### Failures, retries and what they mean
- **Live security check 'protected marker appears nowhere under InterLLM's data'** failed once on the final run because the check script itself contained the marker string and had been imported as a test project. Not a leak (the real protected file's content appeared nowhere); the script now assembles the marker at run time, and the check passed 41 of 41 afterwards.
- **`add-project` refused to add a directory again after `remove-project`, and after a directory was re-cloned** (found while preparing the regression): fixed with an owner-confirmed re-attach and an audited re-pin, with tests.
- **Unknown `/api/...` path returned the HTML page with status 200** (found by the live security checks): fixed so it is a JSON 404, with a regression test.
- **Stale imported copy after editing a project outside InterLLM:** found while benchmarking; added `./interllm refresh-project NAME`, a unit test and documentation.
- **Browser suite S08, first run only (analysis request: "Explain how this repository works. Do not modify any files").** FAILED in the harness: it waited 600 s and gave up. The task had been held back by memory admission (about 2 GiB free, below the floor) and the model repeatedly tried `create_file` and `modify_file` despite the instruction; the platform refused every edit and the task ended `COMPLETED` with "no files were changed" after 182 s of model time. The platform behaved correctly; the model did not follow the instruction.
- **API acceptance, copy of InterLLM itself, loosely worded prompt (failed in both runs).** FAILED: the model described the change in prose without making an edit (`tool_calls: 0`); the platform correctly reported "no files were changed" and marked the account unverified. A retry with a more precise prompt succeeded and passed all 10 checks both times. The loosely worded attempt counts as a failure of the model; it shows that small models need precise prompts.
- **Benchmark (`scripts/bench/model_bench.py`).** The first run scored 8 of 10 because my own test procedure had left the imported copy out of date (the original was reverted with Git outside InterLLM). That led to the `refresh-project` command. After refreshing, the run scored 15 of 15. This small suite was used during development and is **not independent evidence** of accuracy.
- **Model quality** overall is in [docs/benchmarks/MODEL_RELIABILITY_2026-12-28.md](docs/benchmarks/MODEL_RELIABILITY_2026-12-28.md): about 84 % on 44 fresh editing tasks, with wide uncertainty.

### Offline run
The whole stack was started inside a network namespace that has only a loopback interface (no DNS, no route; `curl https://example.com` failed). API, sandboxed model, task execution, diff review and rejection worked. Three tasks produced proposals in 12 to 13 s each (9 of 11 checks passed; the two misses are the signing steps). The signing step could not run **in that namespace**: the approval tool refuses to run when `/home` appears owned by someone else, which is how the host's root-owned directory looks inside a user namespace. That is the tool's safe-path check working as designed, and a limitation of this test setup, so offline signing is **not claimed as verified**. The approval tool contains no network code (it imports no socket or HTTP module).

## Not verified (honest list)
- **Everything under "Earlier results, not re-run on this build"**, in particular upgrade in place, uninstall and reinstall; real-model browser and API acceptance; live security checks against a running installation; the offline run; the Git-clone and zip install routes; the operational commands; the gitleaks and Trivy scans (those tools were not installed on the machine used for this build); and the licence inventory.
- **Project execution (tests and builds of your project):** NOT APPLICABLE TO THIS RELEASE. It is disabled; no test or build of a user project was run anywhere, and syntax checks are never presented as test results.
- **Other Linux distributions, other CPUs, a second operating-system user or a separate machine.** The fresh-install runs used a new application home and a new virtual environment under the **same OS account on the same machine**. That is not an independent-machine or second-user test.
- **GitHub Actions on this build:** it has not run on GitHub. Its commands were run locally, and the only CI run so far, on an earlier build, had a failing backend job (see above). Node.js 22 (the version CI uses for the frontend) was not run locally.
- **Detection of a re-created project directory that reuses the old inode number:** the device-and-inode pin cannot detect it; only the content checks apply. This is a documented limit ([threat model](docs/THREAT_MODEL.md)), not a verified protection.
- **Zenity (GTK) folder dialog:** the KDialog path and the terminal path were exercised; Zenity was not shown to open a window.
- **The 3B model** was not loaded (not enough free memory) and is not evaluated.
- **GPU builds, macOS, Windows, WSL.**
- **Remote profile (TOTP):** disabled, unsupported, tested only by unit tests.

## Re-running
Backend tests (CI uses Python 3.13):
```sh
python3 -m venv .venv && .venv/bin/pip install --require-hashes --no-deps -r backend/requirements.lock
.venv/bin/python -B -m pytest backend/tests -q
```
To put pytest's temporary directories on another filesystem, add `--basetemp=DIR`; keep `DIR` short, because Unix socket paths are limited to about 100 characters. Run it in a Git checkout: in an extracted archive 37 hygiene tests skip. Run one suite at a time on a small machine: the model-gateway test applies the real memory admission check (at least 800 MiB available), and it failed with `memory admission denied` here when several suites ran at once.
Static analysis and advisories (install the tools in a separate environment, as CI does):
```sh
pip install ruff bandit pip-audit
ruff check backend scripts eval frontend/e2e --select E9,F63,F7,F82,F401,F841
bandit -q -r backend/app backend/publisher scripts -lll                # the CI gate
bandit -q -r backend/app backend/publisher backend/runner scripts      # full results (69 files)
pip-audit -r backend/requirements.runtime.lock --no-deps --disable-pip
pip-audit -r backend/requirements.lock --no-deps --disable-pip
```
The complete list of scanner commands, with their scopes, is in [docs/security/SCAN_RESULTS.md](docs/security/SCAN_RESULTS.md#commands).
Frontend:
```sh
cd frontend && npm ci --ignore-scripts && npm run typecheck && npm run build && npm audit && npm audit --omit=dev
```
Repository checks, SBOM and release archives (the archive builder refuses to write inside the repository, so give it new directories outside it):
```sh
python3 -I -B scripts/release/scan_secrets.py && python3 -I -B scripts/release/check_docs.py
python3 -I scripts/release/make_sbom.py "$(mktemp -d)/sbom.json"     # compare it with docs/security/sbom.cdx.json
python3 -I -B scripts/release/make_release_archive.py ../release-a
python3 -I -B scripts/release/make_release_archive.py ../release-b && cmp ../release-a/SHA256SUMS ../release-b/SHA256SUMS
```
Workflow lint (install `actionlint` and `shellcheck` first):
```sh
actionlint .github/workflows/*.yml
shellcheck -S warning install.sh scripts/model/build_llama.sh scripts/run_local.sh scripts/run_model.sh
```
Browser acceptance (needs an installed instance, Playwright and `frontend/e2e/ptyrun.py`): see the header of `frontend/e2e/local.mjs` for the environment variables. Never run the e2e or benchmark scripts against a project you care about without reading them: they apply approved changes to the project you point them at.

# Phase 2B completion report

**23 December 2026 · Preparation delivered · NO-GO for Phase 2C provisioning**

## Executive summary

The repository now contains an identity and filesystem design, a closed worker configuration profile, an offline source verifier, local policy tests and a reversible commissioning proposal. Docker accepted the daemon example at parse time. Eleven cached archives matched their local digests and signatures. Six indexed candidates lacked archives, and gVisor lacked a matching local entry. The worker, runtime, model and application remain uncommissioned.

The [public release audit](../security/PUBLIC_RELEASE_AUDIT.md) is a separate publication decision. It identifies private information in the initial commit even after working-copy redaction. Keep the existing history private pending an owner decision.

## Deliverables

All Phase 2B files below are additions. Each link points to the reviewed file.

| Group | Files |
| --- | --- |
| Review package | [Index](README.md), [repository audit](REPOSITORY_AUDIT.md), [completion report](PHASE_2B_COMPLETION_REPORT.md) |
| Worker design | [Identity](WORKER_IDENTITY_DESIGN.md), [rootless Docker](ROOTLESS_DOCKER_DESIGN.md), [storage](WORKER_FILESYSTEM_DESIGN.md) |
| Qualification and controls | [Isolation](ISOLATION_READINESS.md), [resource governance](RESOURCE_GOVERNANCE.md), [security blueprint](SECURITY_CONTROL_BLUEPRINT.md), [Phase 2C plan](PHASE_2C_READINESS_PLAN.md) |
| Sources | [Supply-chain verification](SUPPLY_CHAIN_VERIFICATION.md), [dependency matrix](DEPENDENCY_MATRIX.md) |
| Inactive launch inputs | [Worker environment](../../config/phase-2b/worker.env.example), [daemon](../../config/phase-2b/daemon.json.example), [systemd unit](../../config/phase-2b/worker.service.example) |
| Inactive policies | [Resource limits](../../config/phase-2b/resource-limits.example), [runtime policy](../../config/phase-2b/runtime-policy.example), [directory modes](../../config/phase-2b/directories.example) |
| Inspection and validation | [Host inventory](../../scripts/phase-2b/inspect_host.py), [source validator](../../scripts/phase-2b/verify_sources.py), [template validator](../../scripts/phase-2b/validate.py), [tree checker](../../scripts/phase-2b/check_tree.py) |
| Test suites | [Control, source and release checks](../../tests/phase-2b/test_controls.py), [file safety](../../tests/phase-2b/test_files.py), [deferred integration](../../tests/phase-2b/test_integration.py) |

The additional release review adds [the audit](../security/PUBLIC_RELEASE_AUDIT.md), [release scanner](../../scripts/security/audit_release.py), [Git exclusions](../../.gitignore) and [Docker exclusions](../../.dockerignore). It updates [README](../../README.md), [SECURITY](../../SECURITY.md), [THREAT_MODEL](../../THREAT_MODEL.md), the [hardware summary](../HARDWARE.md) and the [preflight record](../PHASE_2_PREFLIGHT.md). The architecture and implementation plan were reviewed. No project license was selected.

## Verification results

Commands run from the project root with Python 3.14.10. The results cover the final review tree. Reproducing host checks on another machine can change the inventory. Raw host diagnostics stay out of this record.

| Command or check | Outcome and evidence |
| --- | --- |
| `git --no-optional-locks status --short --branch --untracked-files=all`, `git ls-files --stage` and `git ls-tree -r --name-only HEAD` | **Pass.** Seven baseline files at `67ad1fc`. Final changes consist of the 25 Phase 2B files, four public review additions and five authorized documentation edits. |
| `python -I -B scripts/phase-2b/inspect_host.py` | **Pass for inventory.** Two occupied blocks in each local file. Proposed name absent. Current user manager exposes CPU, memory and PID controllers. Host port availability and the proposed worker's delegation remain unverified. |
| Local conflict check using the operator's occupied subordinate starts with `--uid-start` and `--gid-start` | **Pass for rejection.** Exit 1 with subordinate conflict. Exact host IDs withheld. Repeat with synthetic cases via the unit suite. |
| `python -I -B scripts/phase-2b/validate.py` | **Pass.** Six examples conform to the static closed profile. The worker service and dispatch guards are present. |
| `dockerd --validate --config-file=config/phase-2b/daemon.json.example` | **Pass for parser.** Configuration OK, exit 0. This mode only parses daemon configuration. |
| `systemd-analyze --user verify --generators=no --man=no config/phase-2b/worker.service.example:interllm-engine.service` | **Blocked.** Exit 1. The session denied socket operations including SO_PASSCRED during verifier initialization. Native verification remains open. Static parsing and exact option checks passed. |
| `python -I -B -m unittest discover -s tests/phase-2b -v` | **26 passed, 2 skipped, 0 failed.** 28 tests discovered. The skips require authenticated worker identity/cgroup evidence and a separate gVisor enforcement fixture. No integration test body ran. |
| `python -I -B scripts/phase-2b/check_tree.py` and `python -I -B scripts/phase-2b/check_tree.py --release` | **Pass.** Phase checks covered 25 files and 91 local links. Release checks covered 34 files and 137 local links, including the public docs and scanner. The checks parse and compile Python in memory, validate Markdown anchors and inspect credential indicators, whitespace and Python line width. The two ignore files were reviewed separately. |
| `python -I -B scripts/phase-2b/verify_sources.py` | **Incomplete.** Exit 2 by design. 11 archive matches, 0 signature/hash failures, 6 incomplete. The [ledger](SUPPLY_CHAIN_VERIFICATION.md#offline-archive-ledger) records the exact evidence. gVisor is a separate unresolved requirement. |
| `pacman -Qk docker rootlesskit python go nodejs systemd shadow libseccomp containerd runc docker-compose` | **Pass for presence.** Zero missing files across the eleven packages. |
| `pacman-conf SigLevel LocalFileSigLevel RemoteFileSigLevel` and `pacman -Si docker-rootless-extras` | **Inspected.** Package policy and third-party metadata recorded. The third-party candidate is unverified. |
| `ss -H -ltn '( sport = :8443 or sport = :8000 or sport = :8080 )'` | **Blocked.** Netlink denied access despite a zero utility exit. No listener conclusion. |
| `python -I -B scripts/security/audit_release.py` | **Release hold.** Exit 1. Two matching email fields in original commit metadata. No credential value confirmed. All 36 visible working files, the index, local commit and seven historical blobs are included. |
| `git rev-list --all --reflog --count`, `git --no-optional-locks fsck --full --no-dangling --no-progress` | **Pass for local integrity.** One local commit. Historical exposure requires separate review. |
| `git --no-optional-locks diff --check HEAD`, `git --no-optional-locks diff --no-ext-diff --no-textconv HEAD` and `git diff --no-index --no-ext-diff --no-textconv -- /dev/null "$file"` for each file in `git ls-files --others --exclude-standard` | **Pass for scope and formatting.** Reviewed tracked differences and individual additions, including untracked contents. Exit 1 is the expected difference result for each added file. No staged changes or unrelated project edits. |
| `git check-ignore -v --no-index .env .env.production config/local/config.toml .ssh/id_ed25519 var/state.db models/coder.gguf runtime/events.log snapshots/local config/phase-2b/worker.env config/phase-2b/worker.env.example tests/phase-2b/test_files.py` | **Pass for samples.** Nine private paths excluded. The example and test remain visible. |

An additional in-memory review using Python Markdown and lxml covered 20 Markdown documents and 40 tables. All 172 rendered links were classified, including 35 external references excluded from offline resolution. A static review of subprocess call sites found only local Git and GnuPG operations with argument vectors. Live documentation lookup failed through the research service and direct HTTPS checks failed at DNS resolution. Independent secret scanners, dedicated Python linters and online advisory checks were unavailable. The local checks cannot certify the absence of all secrets, stale dependencies or policy violations.

## Security assessment

The proposed worker uses its own host identity, subordinate mappings, storage, namespaces and a private endpoint. The API can submit scoped grants and sanitized snapshots only. Runsc is mandatory, fallback is denied, and jobs are offline. A separate publisher must confirm the reviewed change against the locked original. Effective security depends on implementation and measured enforcement. The static tests exercise the review code and the example policies only.

## Host modifications

| Change category | Count |
| --- | ---: |
| Packages installed or removed | 0 |
| Linux accounts created or modified | 0 |
| Services enabled or modified | 0 |
| Docker daemon changes | 0 |
| Containers created | 0 |
| Firewall changes | 0 |
| Host network changes | 0 |
| Kernel changes | 0 |

The command record covers repository edits, transient repository-local test fixtures, read-only inspection, package-cache hashing and offline signature verification. No provisioning command from the Phase 2C plan was run. No Git history edit, credential rotation, external publication, commit, push or visibility change occurred.

## Remaining blockers and recommendation

1. Establish an independently authenticated rootless launcher source and pinned runsc release. Complete current upstream, package and compatibility review.
2. Recheck the physical host's grants, network inventory, account records, approved unit origin, mandatory confinement, delegated limits and quota mechanism. Verify the service parser on a permitted host.
3. Obtain an approved change ledger, protected artifacts, tested recovery plan and explicit authority before provisioning. Require actual rootless and gVisor evidence before admitting any job.
4. Recheck available RAM, prove sequential admission, then benchmark the smallest model separately. Keep larger trials, simultaneous execution, external ingress and Phase 3 deferred.
5. Resolve the independent public release hold through owner-approved history and identity treatment, licensing and GitHub controls.

**Next action** · Authorize a read-only review of authenticated upstream release evidence and native unit validation in a host-capable environment. Return the exact signed artifact identities and outstanding compatibility results for a provisioning decision.

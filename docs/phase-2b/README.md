# Phase 2B · Worker preparation and source verification

**23 December 2026 · NO-GO for provisioning.** The current release is a set of inactive examples and offline checks. The worker still needs an approved package source, verified isolation and independent resource controls. The combination of a 1.5B model and a task requires an estimated 6.25 GiB available at cold start. The assessed host fell short by approximately 2 GiB.

## Review order

1. Read the [completion report](PHASE_2B_COMPLETION_REPORT.md) and [repository audit](REPOSITORY_AUDIT.md) for the decision, evidence and scope.
2. Review [identity](WORKER_IDENTITY_DESIGN.md), [rootless Docker](ROOTLESS_DOCKER_DESIGN.md) and [filesystem boundaries](WORKER_FILESYSTEM_DESIGN.md).
3. Resolve the [dependency matrix](DEPENDENCY_MATRIX.md) and [supply-chain findings](SUPPLY_CHAIN_VERIFICATION.md).
4. Review [isolation readiness](ISOLATION_READINESS.md), [resource governance](RESOURCE_GOVERNANCE.md) and [security controls](SECURITY_CONTROL_BLUEPRINT.md).
5. Use the [Phase 2C plan](PHASE_2C_READINESS_PLAN.md) for a separate decision on host changes.

## Reproduce the safe checks

Run from the repository root. Python 3.14 was used here. The static checks require only its standard library. `-I` excludes user startup paths and `-B` prevents bytecode writes.

```sh
python -I -B scripts/phase-2b/validate.py
python -I -B scripts/phase-2b/check_tree.py
python -I -B -m unittest discover -s tests/phase-2b -v
python -I -B scripts/phase-2b/inspect_host.py
python -I -B scripts/phase-2b/verify_sources.py
dockerd --validate --config-file=config/phase-2b/daemon.json.example
systemd-analyze --user verify --generators=no --man=no config/phase-2b/worker.service.example:interllm-engine.service
```

| Check | Boundary and interpretation |
| --- | --- |
| [Template validator](../../scripts/phase-2b/validate.py) | Reads six local examples. Exact typed profiles reject missing, extra or changed values. Policy changes require an independent edit to the validator and review. Exit 0 covers inactive templates only. |
| [Tree checker](../../scripts/phase-2b/check_tree.py) | Reads the four Phase 2B directories, compiles Python in memory, checks formatting, Markdown links and common credential indicators. Use the supplied flags to avoid extra cache files. |
| [Control tests](../../tests/phase-2b/test_controls.py) and [file tests](../../tests/phase-2b/test_files.py) | Use in-memory mutations and temporary regular files, links and a FIFO under the test directory. Fixtures are removed at teardown. |
| [Host observations](../../scripts/phase-2b/inspect_host.py) | Reads local account records, procfs, sysfs and executable presence. Optional `--uid-start` and `--gid-start` take two reviewed candidate starts. Conflicts produce a nonzero exit. It neither queries a daemon nor reserves IDs. |
| [Source verifier](../../scripts/phase-2b/verify_sources.py) | Requires Arch pyalpm, GnuPG, local sync databases and package cache. Reads only local evidence, with a temporary in-memory public keyring. Exit 1 indicates failure and 2 indicates incomplete evidence. |
| Docker and systemd parsers | Docker validation exits after configuration parsing. The unit verifier loads the example using a temporary unit name in memory. Availability of the user manager's verification facilities varies by session. |
| [Integration evidence checks](../../tests/phase-2b/test_integration.py) | Two explicitly skipped tests. Separate approval and authentic host evidence are required. Their bodies cannot start a job. |

The six examples carry the label **TEMPLATE — NOT INSTALLED OR ACTIVATED**. Direct installation is prohibited. The service has an unconditional failing start condition, the runtime policy disables dispatch, and the daemon endpoint contains an unresolved numeric identity. The [project overview](../../README.md) describes the overall scope.

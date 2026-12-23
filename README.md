# Local LLM development agent

**Phase 2B · Design and offline validation.** This project aims to help developers inspect a chosen repository, propose changes, run checks in disposable workspaces and review the exact changes before publication. The current checkout contains design documents, inactive configuration examples and local verification tools. It has no runnable agent or web endpoint.

## How the proposed agent works

An authenticated web client submits a task to FastAPI. A private llama.cpp instance proposes structured actions. The API checks the user's rights, the selected project, the operation and the budget. A dedicated runner would execute authorized operations in a separate rootless Docker engine using gVisor.

Jobs receive a filtered snapshot. Test writes expire with the job. A separate publisher would require a fresh approval tied to the final diff, recheck the original checkout and record the outcome. Only the runner would have access to the worker engine socket. See the [architecture and data flow](ARCHITECTURE.md), [security contract](SECURITY.md) and [threat model](THREAT_MODEL.md).

## Safe local demonstration

Review the checkout first. Run these commands as an ordinary user in the repository root with Python 3.14 on Linux. They use the Python standard library. Temporary fixtures stay under the test directory and are cleaned up after the tests.

```sh
python -I -B scripts/phase-2b/validate.py
python -I -B scripts/phase-2b/check_tree.py
python -I -B -m unittest discover -s tests/phase-2b -v
```

The validator checks six locked examples. The tests exercise policy rejection and local file handling. Two skipped integration checks require separate host evidence. The demonstration needs neither a model nor engine access. Keep the examples inactive. Treat diagnostics from the optional host and package tools as private.

## Implementation status and limitations

| Available now | Requires later commissioning |
| --- | --- |
| Worker identity, storage and resource designs | A dedicated account, independent Docker daemon, quota evidence and a verified gVisor runtime |
| Offline template checks and package-cache inspection | Approved installation artifacts and current release verification |
| Snapshot, approval, reporting and cancellation specifications | Importer, runner, tool gateway, publisher and durable task management |
| CPU inference budget and acceptance plan | Local model benchmarks, authenticated UI, live events and report exports |

Deployment prerequisites include Linux user namespaces, independent subordinate IDs, cgroup v2 delegation, mandatory confinement, offline job networking and adequate memory for the selected profile. Runtime enforcement and model performance remain unverified. See [hardware sizing](docs/HARDWARE.md), the [implementation plan](docs/IMPLEMENTATION_PLAN.md) and the [Phase 2B review](docs/phase-2b/README.md).

## Release and reporting

Public release is blocked pending review of repository history, contributor privacy and distribution terms. No project license has been selected. Consult the [public release audit](docs/security/PUBLIC_RELEASE_AUDIT.md). Report sensitive findings privately through an owner-approved channel. Exclude personal identifiers, credentials and raw host logs from issues and pull requests.

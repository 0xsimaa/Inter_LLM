# Repository audit

**Baseline** · 23 December 2026, branch `main`, commit `67ad1fc`. The working tree and index were clean at entry. The repository contained seven tracked Markdown files. There were no application sources, launch scripts, service definitions, tests, model files or credentials among the tracked files.

## Source of truth

| Evidence reviewed | Conclusion for this phase |
| --- | --- |
| [README](../../README.md) and [architecture](../../ARCHITECTURE.md) | FastAPI owns authorization, a local llama.cpp model proposes operations, and a dedicated runner owns jobs. Project import, test copies, diff production and optional journaled publication are distinct stages. |
| [Threat model](../../THREAT_MODEL.md) and [security contract](../../SECURITY.md) | Treat prompts, repositories, build code and logs as untrusted. Require scoped grants, offline execution, explicit approval, bounded resources, cancellation and durable evidence. |
| [Hardware assessment](../HARDWARE.md) | Establishes CPU-only sizing and a 2 GiB host reserve. The original capacity samples describe an earlier time window. |
| [Implementation plan](../IMPLEMENTATION_PLAN.md) | The broad Phase 2 milestone has been split. This review covers preparatory artifacts. The application and real jobs belong to later milestones. |
| [Phase 2 preflight](../PHASE_2_PREFLIGHT.md) | RootlessKit failed before a process started. The Codex namespace has one mapped ID, an empty capability bounding set and read-only cgroups. Retain this evidence for the session. |
| Phase 2A conversation and operator's Phase 2B host inventory | The prior feasibility report was delivered in chat. No standalone Phase 2A file exists at the baseline. The operator supplied direct host evidence and workload counts. |

## Reconciled findings

- Git now resolves a work tree. Phase 1's empty-directory observation predates the initial commit.
- The operator assessed a CPU-only x86-64 Linux reference system with user namespaces, cgroup v2 and constrained RAM. The [reference sizing](../HARDWARE.md) and the later [resource policy](RESOURCE_GOVERNANCE.md) retain the admission thresholds.
- The operator verified full mappings and root-owned, capability-bearing helpers on the host. The managed session exposed a restricted namespace. Its mapping error does not establish a host incompatibility. Effective worker behavior still requires measurement.
- The current operator has administrative access to a system daemon. Both existing subordinate allocations are occupied. Require an independent identity with a disjoint range in each file.
- A system Docker daemon with existing containers, images and networks shares the machine with other virtualization workloads. Their state and topology remain operator-private. The session cannot establish a complete live inventory.
- Proposed internal service ports may coincide with host listeners. Require independent checks for all bindings. The proposed worker has zero published ports.
- The mandatory confinement baseline requires verification. The mandatory access-control requirement, storage quotas, user-manager delegation for a new worker and combined rootless/gVisor behavior remain open. The smaller 1.5B model is the first candidate subject to admission. 3B is deferred.

## Changes and dependencies

Phase 2B adds design records, inactive examples, read-only inventory tools and local tests. The additional public release review sanitizes existing documentation and adds exclusion rules and a release scanner. The exact inventory appears in the [completion report](PHASE_2B_COMPLETION_REPORT.md). Preserve the existing rootless requirement, snapshot approval flow, independent publisher and local-only operation. Phase 2C depends on a new operator decision and the prerequisites in the [readiness plan](PHASE_2C_READINESS_PLAN.md). Runtime qualification, benchmarks and end-to-end proof remain later gates.

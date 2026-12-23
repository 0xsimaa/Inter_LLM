# Threat model

**Phase 1 design review** · These risks apply to the proposed system. Implementation and runtime evidence are pending.

## Scope and trust

Protect the host and its credentials, unrelated repositories, the selected project's integrity, private source, user sessions, approvals, model context, service availability and the accuracy of task reports.

Assume an anonymous internet client, an authenticated user with limited rights, an untrusted repository or dependency, a misleading model and a compromised job. Treat all task content as potentially hostile, including test logs, paths, diffs and the model's final answer. An authorized project reader can learn everything included in their task snapshot. Restrict the snapshot accordingly.

The local operator controls provisioning, memberships, release digests, policy and supported project roots. The host kernel, runtime, identity verifier, API policy engine, runner and project I/O services form the trusted computing base. A compromised operator or host can invalidate local controls and evidence. A compromised control service can misuse its own grants. Isolation should limit the resulting access even when application policy fails.

## Decisions with the greatest impact

1. **A writable live mount defeats file approval.** Repository code can write any file visible to its process. Supply disposable copies and require a separate exact-manifest approval for publication.
2. **The engine client is privileged.** Rootless operation still gives the client broad authority over its account. Dedicate an OS identity, daemon and data directory to the runner. Give that identity access only to the worker's assets.
3. **The runtime profile needs proof.** AppArmor is inactive in the observed kernel and the proposed gVisor combination is unqualified. Require verified isolation for public jobs or move the worker into a separately reviewed VM.
4. **Execution evidence has limits.** A repository controls its own tests and their output. Record the actual command, revision, exit and independently observed resource state. Use operator-maintained checks for claims requiring independent verification.
5. **Memory pressure affects the entire laptop.** About 5 GiB was available with zero swap. Keep one active task, reserve capacity for the host and refuse work before memory pressure threatens the control services.

## Attack surface and controls

Priority reflects the potential consequence if a boundary fails. **Critical** risks can affect the host, another project or a real checkout. **High** risks can disclose task data, disrupt service or undermine evidence. The last column defines what a reviewer should require before enabling the feature.

| Boundary and priority | Failure or unwanted effect | Required design control | Evidence for review |
| --- | --- | --- | --- |
| Internet to edge · High | Unbounded requests or accidental publication of a private API | Single TLS origin, fixed routes, size and rate budgets, default-deny forwarding and private listeners | Approved listener, route and firewall inventory for IPv4 and IPv6 |
| Browser to session · Critical | Identity confusion, forged state change or reused session | Verified passkey origin and challenge, server session rotation, CSRF tokens, expiry and revocation | Auth decisions tied to current user, origin and expiry |
| User to project · Critical | Another user's files, events, approvals or reports become visible | Enforce subject, membership, project and task ownership on every object and stream, including replay and export | Access matrix covers history, live events, cancel, reconnect and revoked grants |
| Model and inputs to policy · Critical | Prompt or repository content claims permission, changes tool scope or fabricates completion | Strict schemas, immutable policy, user grants checked out of band, separate observations and instructions | Every dispatched operation has a matching validated grant and decision |
| API to model · High | Remote inference, unintended network requests, inherited context or excessive data disclosure | Fixed local endpoint and weights, constrained inputs, no URL resolution or redirects, clear context between users, bound snippets | Local generation works offline, model has no project mounts or service credentials |
| API to runner · Critical | Overbroad engine authority or a replayed job starts work outside the task | Private peer-authenticated channel, short lease, action digest, one-use ID, compiled job templates and single worker identity | Created job specification matches the approved template and lease |
| Import and file tools · Critical | Traversal, link following, nested mounts, stale paths or special files expose unrelated data | Pre-enrolled fixed roots, descriptor-relative resolution, regular-file and link checks, immutable manifests | Every imported and emitted record belongs to the selected export set |
| Job to host · Critical | Privilege gain or container escape affects the host, daemon or other workloads | Stronger runtime, dedicated rootless daemon, private namespaces, seccomp, restricted filesystem, no credentials, devices or management sockets | Effective runtime, mounts, device policy, identity, syscall profile and namespace records |
| Job to network · Critical | External disclosure, SSRF or access to internal services | Offline jobs, fixed API destinations, egress controls on services and offline dependency bundles | Network policy and interface inventory show only approved channels |
| Dependency supply · High | Unreviewed artifacts or install behavior compromise the candidate | Operator-pinned images and model, lockfile and artifact digests, explicit install approval and disposable environment | Recorded bundle identity, approval and scoped installation outcome |
| Workspace to checkout · Critical | Sensitive edits bypass approval, overwrite concurrent work or leave a partial update | Versioned candidate, fresh independent approval, exclusive writer, precondition check, journal and post-write verification | Base and final manifests, review receipt, recovery or conflict state |
| Job to host resources · High | CPU, memory, process, inode, output or disk exhaustion | Admission control, cgroup ceilings, bounded filesystems, output budgets, watchdog and kill deadline | Effective limits and measured peaks, recorded limit events and cleanup |
| Output to UI or export · High | Active content, secrets, forged log entries or false passing status | Plain-text rendering, redaction before storage and streaming, escaped exports, trusted event envelopes and independent exit capture | Same scoped, redacted evidence in UI, Markdown and JSON |
| Persistent state to next task · Critical | Old workspace, approval, model context or process crosses identities | Partition snapshots by owner and project, expire grants, clear context, reconcile jobs before admission | Restart evidence ties each retained object to an authorized owner and expiry |
| Cancellation and failure · High | Orphaned processes, duplicate actions or an incorrect success report | Fenced leases, idempotent operation IDs, runner watchdog, durable state changes, verified cleanup | One terminal record, reconciled side effects and confirmed job termination |

## Residual risk and release decision

- A failure in the kernel, runtime or runner remains possible. Evaluate the actual rootless and gVisor combination under the intended workload. A VM adds a separate kernel at a memory and operational cost.
- A secret can appear inside an otherwise allowed source file. Use dedicated sanitized checkouts and review project scope before enrollment. Redaction is a secondary measure.
- A compromised API may read data within its connector grants and produce misleading UI. The publisher must independently verify a fresh approval bound to the exact change. Keep independent review available through the diff export.
- Local audit storage can be altered by a host administrator. A higher assurance deployment would require a separately protected audit destination and a new data-handling review.
- Public access depends on verified runtime controls, resource headroom, route isolation, authorization, recovery and explicit deployment approval. An unverified requirement keeps the affected feature disabled.

See the [security contract](SECURITY.md) for enforcement rules and the [implementation plan](docs/IMPLEMENTATION_PLAN.md) for the release gates.

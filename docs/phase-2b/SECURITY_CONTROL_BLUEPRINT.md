# Security control blueprint

These are requirements for later implementation. The [stored examples](../../config/phase-2b/runtime-policy.example) enforce a locked review profile in static tests. Runtime execution remains disabled.

## Control ownership

| Threat or failure | Enforcer and decision | Required evidence |
| --- | --- | --- |
| Impersonation or cross-project access | API verifies an operator-enrolled passkey, exact origin and challenge, rotates the session, checks project grants and task ownership on every mutation, stream, replay, report and export. Enforce CSRF protection, idle and absolute expiry. | Principal, grant version, request and authorization decision |
| Excessive runner authority | Operator provisions a dedicated worker without administrative groups or personal data access. API has permission only for typed RPC. Runner authenticates peers and verifies a one-use task grant bound to user, project, request digest, revision, expiry and policy. | Peer identity, nonce consumption and scoped receipt |
| Untrusted instructions | API treats prompts, comments, READMEs, files, build output and dependency text as data. Reject unknown tools, extra fields, unsafe types, oversized requests and prompt-supplied permissions. Job profile fixes the executable, arguments, working directory and permitted files. | Schema version, redacted argument summary, decision and denial reason |
| Unauthorized sensitive actions | Require explicit fresh approval for a protected edit, deletion, install or publication. Present the exact diff or bundle identity. Reject stale, changed or repeated approvals. Hard denials such as a system daemon request remain unconditional. | Approval scope, reviewer, challenge binding and expiration |
| Host authority through Docker | Only the runner uses a pinned private Unix endpoint. Verify peer, directory ownership, namespace, engine identity and storage roots. Disallow arbitrary Docker API passthrough, client environment overrides, shell strings, image choices and host mounts. | Observed engine ID, effective template digest and registration |
| Runtime substitution | Resolve the approved runtime and image by verified digest. Require rootless Docker with runsc, systrap and all confinement evidence. Reject any alternate runtime. | Runtime process identity and verified policy versions |
| Guest privilege | Numeric `user`, `privileged=false`, `cap_drop=ALL`, empty `cap_add` and `devices`, `no_new_privileges=true`. Apply a reviewed syscall policy and an active mandatory policy such as AppArmor or an approved equivalent. | Effective guest and host identity, device inventory, seccomp and confinement status |
| Host process or namespace access | Require `pid`, `ipc`, `uts` and `cgroupns` private. `userns` must retain the verified daemon mapping. Reject host namespace joins and sharing with unrelated jobs. | Actual namespace identities and mappings |
| Host data or persistence | `read_only_root=true`, empty `host_mounts`, bounded `writable_tmpfs` only at approved paths. Reject image-declared writable volumes, secrets, extra sockets and inherited credentials. | Mount, environment and device allowlists, data digest and cleanup receipt |
| Network access | `network=none`, empty `published_ports` and offline runtime namespace. Require no external connectivity, DNS resolution, host endpoints, model, daemon, management or peer services. Disable service-side arbitrary URL requests and redirects. | Interface, route, publication and service policy evidence |
| Dependency trust | Only an independently authorized, reviewed digest-locked offline bundle may be installed into a disposable copy. Treat install hooks as untrusted code. External retrieval requires a separate policy decision. | Bundle digest, lockfile digest, approval and discarded writes |
| Exhaustion or hanging jobs | API admission, runner watchdog, bounded queue, cgroups, per-process limits, storage caps and aggregate output limits. | Observed usage, counters, deadline, termination and reclamation |
| Malicious output or secret disclosure | Redact before persistence, inference or transport. Escape controls, HTML, Markdown and path display. Use bounded plain text and opaque IDs. Preserve safe tool statuses separately from untrusted output. | Redaction, truncation and stream sequence markers |

Refer to the [base security contract](../../SECURITY.md) for session durations, tool definitions and denial rules. Arbitrary repository code can run inside a build profile. Treat the entire build copy as disposable.

## Snapshot and publication protocol

1. Verify a selected registered root and a read grant. A dedicated read-only importer filters source, rejects unsafe entries and seals a manifest of eligible paths, file types, modes and byte digests, including pre-existing edits. Record exclusions. Halt on a changing import or ambiguous path.
2. Stream permitted records to the one task lease. Check each path under pinned descriptors following the [filesystem policy](WORKER_FILESYSTEM_DESIGN.md). Job code cannot see a live checkout. Only an authorized edit operation may advance the candidate by compare-and-swap on the prior digest.
3. Run checks against the exact candidate. In a separate clean job with isolated Git configuration and no hooks, compare two sealed directories with `git diff --no-index --no-ext-diff --no-textconv --binary --no-renames -- before after`. Interpret 0 as equal and 1 as changed. Other outcomes block publication.
4. Reconcile raw paths, modes, directory records, binary bytes, additions and removals against independent manifests. Reconstruct the candidate from the baseline and authorized file blobs in a disposable verifier. Require exact equality, a complete bounded diff and validation receipts. Reject unexpected files and stale tests. Compute SHA-256 over the exact diff bytes and bind it to both manifests.
5. Show a complete review with escaped paths, actions and reasons. Require a fresh, independently verified assertion for the principal, project, task, base, candidate, diff hash, policy, expiry and single-use nonce. Any changed value requires a new review.
6. A restricted publisher holds exclusive write access to an enrolled managed checkout. Recheck authorization and the original tree under its lock. A changed base, concurrent external writer or expired approval blocks application. Apply only approved regular-file records with descriptor-relative writes, same-filesystem staging and a durable journal. Verify the resulting manifest. Recover partial multi-file changes under the lock or quarantine them. Never run checkout code or hooks on the host.
7. Persist the receipt and reconcile cancellation, cleanup and generation state. Distinguish staged, applied, stale, denied, failed, cancelled and uncertain outcomes. Completion requires objective evidence for the requested result.

## Independent event and recovery contract

Maintain an append-oriented ledger outside worker control. Store a transactional event sequence and dispatch intent before any side effect. A unique operation ID binds retries to an existing outcome. Refuse a new side effect if the ledger is unavailable. Cleanup remains possible under the runner watchdog.

| Event | Required fields beyond task ID, sequence, actor ID, project ID, policy, event type and UTC time |
| --- | --- |
| Creation and snapshot | Request ID, safe prompt summary, snapshot ID, base revision, filters and admission measurements |
| Proposal and decision | Tool name, schema version, redacted typed arguments, request digest, reason, grant, approved or rejected status |
| Approval | Reviewer identity, decision, exact scope, nonce reference, revision, diff or artifact hash and expiry |
| Execution | Start and finish, job identity, relative working directory, approved command profile, safe command arguments, exit code or termination reason, duration, output summary and truncation |
| Validation | Actual check profiles, result, candidate digest, cgroup and storage peaks, limit events, artifact IDs and digests, Git diff hash |
| Publication | Rechecked base, exact applied changes, approval reference, journal and recovery outcome, observed final manifest |
| Cleanup and completion | Revoked lease, exit verification, remaining resources, cleanup status, final result, limitations and outstanding work |

Never record raw authentication material, model private reasoning, host paths, personal logs or full environment dumps. Restrict artifact access independently. Recheck authorization during stream delivery. On cancellation, revoke approvals, stop inference, request graceful termination for two seconds and then stop the complete job. Verify runtime cleanup. Reconcile publication receipts before any retry. A missing outcome blocks success.

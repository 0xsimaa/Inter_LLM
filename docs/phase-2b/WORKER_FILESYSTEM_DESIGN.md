# Worker filesystem and storage policy

The [directory specification](../../config/phase-2b/directories.example) maps absolute paths to owner, group and mode. `status` marks the inactive release. The layout below includes future dynamic paths and quota targets. The implementation must prove filesystem support before admission.

## Ownership and lifecycle

`W` means user and group `interllm-worker`, `A` means future separate user and group `interllm-api`, and `J` means guest UID and GID 10001. `B` expands to `/var/lib/interllm-worker`. `R` expands to `/run/user/@WORKER_UID@/interllm`. Every persistent task path uses a random server-issued identifier. Numeric values are proposed upper bounds.

| Location | Owner and mode | Use and trust | Persistence, quota and cleanup |
| --- | --- | --- | --- |
| `B` | root, worker group 0750 | Immutable parent for fixed roots | Persistent, no loose data. Remove empty after decommission. |
| `B/home` | W 0700 | Worker home. Treat writable state as untrusted. | Persistent 64 MiB and 2,048 entries including client settings. Review drift at restart. |
| `B/home/.config/docker` | W 0700 | Private client settings, no credentials or contexts for other engines | Within home cap. Reset from approved defaults on drift. |
| `/etc/interllm-worker` | root, worker group 0750 | Trusted launch configuration, files 0640 | Versioned, 1 MiB and 32 files by release manifest. Restore previous approved version on failure. |
| `B/docker` | W 0700 | Private Docker data, managed containerd store and preverified images. Layers may contain untrusted data. | 8 GiB and 200,000 inodes aggregate initial ceiling. Remove only identified worker objects after reconciliation. |
| `R` and `R/exec` | W 0700 | Volatile socket, PID and executor state, sensitive | 64 MiB and 2,048 entries including volatile runtime helpers. Verify removal after shutdown. |
| `R/docker.sock` | W 0660 or stricter | Sole engine control endpoint, no untrusted readers | One socket. Check ownership and peer, let engine release it. |
| `B/tasks/<task>` | W 0700 | Active task root, sealed baseline and candidate revisions. Untrusted source. | 512 MiB and 50,000 entries per task including staging. Delete on verified completion. Persistence off initially. |
| `B/quarantine/<task>` | W 0700 | Untrusted cleanup staging and uncertain snapshots | Same bounded store as tasks. Quarantine retains the task's charge and blocks reuse. Manual reconciliation required. |
| `/work` inside job | J 0700 | Private working copy, untrusted | 256 MiB and 16,384 entries on tmpfs. Destroy with job. |
| `/work/.cache` inside job | J 0700 | Per-job build cache, untrusted | Shares work limit. No cross-job cache reuse. |
| `/tmp` inside job | J 0700 | Temporary writes, untrusted | 64 MiB and 4,096 entries on tmpfs. Destroy with job. |
| `/dev/shm` inside job | Private job mount, 1777 | Runtime shared memory, untrusted | 32 MiB and 1,024 entries. Verify guest isolation and cleanup. |
| `/var/lib/interllm-api/audit` | A 0700 | Independent ledger containing redacted observations | 512 MiB and 8,192 files including SQLite WAL. Limit events to 2 MiB per task, 30-day reporting window. Refuse admission before loss of required evidence. |
| `/var/lib/interllm-api/artifacts` | A 0700 | Controlled untrusted diffs and reports | 1 GiB and 8,192 entries. 8 MiB full diff, 30-day expiry. Recheck owner on retrieval. |

The operator controls parents of security-sensitive roots. Create private children with mode 0700 and regular files 0600 unless explicitly listed. Bound writable paths through enforced filesystem or volume quotas and tmpfs size and inode limits, plus application accounting. Reserve 64 MiB of the task budget for cleanup and keep 10 GiB free on the hosting volume as a proposed safety margin for unrelated workloads. The 8 GiB engine budget targets a small pinned pilot image set. The 512 MiB task cap allows two 64 MiB source trees, an intermediate revision, diff and recovery records. Monitor the WAL, runtime state, helpers and system journal separately. Rate-limit and redact service logs. A stock ext4 mount or Docker storage option alone cannot establish these limits.

## Import, execution and trust boundaries

1. Only a project-specific importer sees an enrolled checkout. Pin its identity and an approved read-only export set. Deny links, nested mounts, VCS internals, personal credentials, unexpected file modes and unstable reads. Cap source bytes, file count and individual records before allocation.
2. Stream bounded regular-file records with canonical relative names, length, permitted mode and digest. Reject empty components, absolute paths, dot segments, ambiguous encodings, duplicates and collisions. Disallow archives as a project interchange format. Store no user-supplied host path. Reject any dependency bundle needing uncontrolled extraction.
3. Resolve under pinned directory descriptors. Require Linux `openat2` with beneath, no symlinks, no magic links and no mount crossings. Use no-follow descriptor-relative parent operations, exclusive creation, single-link regular-file checks, and identity and digest rechecks on open objects. Forbid device nodes, sockets and FIFOs. Stop on unexpected entries or unsupported semantics.
4. Provide only sanitized bytes to the job. Keep mounts private, read-only root, bounded temporary mounts with nodev and nosuid. Use noexec for scratch where compatible. Executable build products require an approved profile within disposable space. Deny external credentials and shared package caches.
5. A dedicated edit operation advances only a verified candidate manifest. Discard arbitrary command writes. A separate publisher and recovery journal sit outside all worker directories.

## Safe cleanup

Fence the task, revoke capabilities and stop the associated containers. Verify all runtime processes and mounts are gone. Pin the task root and compare its identity, ownership and lease against the ledger. Atomically move it within the same bounded filesystem into quarantine. Remove only recorded, single-link regular files and known directories bottom-up using parent descriptors. Recheck identities and remaining charges. Reject unexpected files, links or mounts, preserve evidence and block the next task. Record removal, charged bytes, timestamps and any unresolved objects before releasing the lease.

A restart resumes reconciliation from the durable receipt. A missing receipt keeps work suspended. Worker code never recursively traverses the host, runs untrusted cleanup hooks or prunes unrelated engine data. Optional snapshot persistence later requires separate authorization, a 24-hour expiry, a fresh owner and project check and a separate aggregate cap.

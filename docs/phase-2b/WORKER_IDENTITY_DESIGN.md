# Dedicated worker identity

## Authority and account lifecycle

The proposed local identity `interllm-worker` owns one private rootless engine and its runner. It receives bounded file records for the currently authorized task. The runner and daemon share the authority of this identity. A compromise of either can affect all worker-owned storage. Limit that storage to an active lease and quarantine, and keep the checkout, audit ledger and approval keys outside it.

1. Reserve a new host UID and a new same-name primary group using the host account allocator after approval. Use a locked system account, shell `/usr/bin/nologin`, no password authentication, SSH keys, interactive sessions, sudo, polkit administration or supplementary admin groups. Check effective group membership and sudo rules, including group and directory-service grants.
2. Place home at `/var/lib/interllm-worker/home`, mode 0700, worker-owned. Use a root-controlled parent, no skeleton credentials, a clean service environment and no agent forwarding. Deny traversal of operator homes, personal profiles, keys, unrelated repositories and service secrets through effective permissions and mandatory policy. Verify parent paths, inherited ACLs, mounts and group membership. World-readable material elsewhere on the host requires explicit confinement. An isolated account alone cannot protect it.
3. Give the identity its own systemd user manager. A non-interactive account may require operator-approved lingering for boot-independent execution. Record prior state. Confirm the manager creates a private runtime directory and delegates CPU, memory and PID controllers. Scope the unit to this account even if an administrator installs its definition in a shared user-unit search path. Keep the approved unit, launch environment and release configuration under administrator control and check effective unit origin and overrides.
4. Use authorization leases, one task per worker, a maximum lifetime and explicit cleanup receipts. Repeat identity and grant checks at every startup. Suspend dispatch on drift or an unresolved receipt.

## Subordinate identities

| Item | Observed or required |
| --- | --- |
| Operator's subordinate UIDs and GIDs | One occupied 65,536-ID block per namespace |
| Additional occupied intervals in the two local files | The adjacent block in each file is also occupied |
| Local allocation defaults | Count 65536 for each type. Resolve min/max on the target at review time. |
| Worker name | Absent from the local password and group files during the review |
| New assignment | Require one contiguous block of 65,536 or more in each namespace, disjoint from all existing entries and actual principal IDs in that namespace. No range reserved. |

Use the [inventory checker](../../scripts/phase-2b/inspect_host.py) as a local conflict screen. Its candidate mode tests exactly 65,536 values with inclusive endpoints. Full host verification must also cover name service switch (NSS) providers, numeric and name-based grants, any centrally allocated IDs, actual UIDs, primary and supplementary GIDs and the worker's own IDs. A gap observed in a local file is time-sensitive. Recheck under exclusive administrative coordination immediately before allocation, then read back both maps. Reject a partial, overlapping or conflicting assignment. Avoid assigning real user IDs to a container. Confirm the image's largest numeric owner fits the actual mapping.

## Filesystem and IPC

| Object | Host owner and mode | Boundary |
| --- | --- | --- |
| Home and client configuration | Worker and primary group, directories 0700, files 0600 | Private client state, zero registry credentials |
| Authoritative daemon configuration | Root with worker primary group, 0750 directory and 0640 files | Readable only to launch the worker. Separate from worker-owned client settings. |
| Docker data and task roots | Worker and primary group, 0700 | Separate bounded stores. Engine layers may contain mapped owners. |
| Runtime directory | Worker, 0700 under the systemd-managed per-UID directory | Volatile engine state with private traversal |
| Engine socket | Worker and private group, target 0660 or stricter | Require owner-only effective access via parent permissions and a single-member group. Reject extra ACLs. |
| API-to-runner channel | Dedicated RPC socket, runner owner, restricted API group 0660 in a separate IPC directory | API receives typed RPC access only. Authenticate peers and grants. Restrict access to the one IPC path. |

The numeric engine group inside the rootless namespace must resolve to the worker's host group. Inspect actual ownership before accepting the endpoint. Keep the socket inaccessible to the model, web services, jobs and other OS users. The [filesystem specification](WORKER_FILESYSTEM_DESIGN.md) defines storage limits and cleanup.

## Threats and verification checklist

- [ ] Confused identity — prove unique name, primary group, local and NSS ranges, locked account, nologin, absent administrative rights and no access to the system Docker or containerd sockets.
- [ ] Personal data disclosure — verify denied traversal and access to unrelated project roots with the intended policy active. Use operator-controlled permission evidence without reading personal file contents.
- [ ] Unit replacement — inspect effective unit location, drop-ins, inherited variables, binary digests, socket endpoint, parent ownership and cgroup membership.
- [ ] Cross-task disclosure — confirm fresh task identity, bounded snapshot, no reuse of writable caches and verified destruction before the next lease.
- [ ] Host impact — confirm mandatory confinement, quotas and delegated resources survive restart. Recheck after kernel, package or identity changes.

## Suspension, recovery and removal

Revoke leases and publishing privileges first. Stop only the identified worker units after approval. Reconcile journals, quarantine unknown work, preserve audit evidence and wait for mapped processes to exit. Inventory worker-owned and subordinate-ID-owned files on every enrolled volume. Restore only verified configuration and sealed, authorized records to an isolated replacement. Recheck the identity and requalify before dispatch.

For decommissioning, record prior lingering state and remove only newly granted persistence. Require a separate reviewed deletion inventory. Retire the account and its private group after proving exclusive ownership and clearing all residual mappings, files and permissions. Check provider-specific subordinate records after account removal and retain the allocation hold until cleanup is proved. Avoid recursive home deletion or immediate UID reuse. The [rollback plan](PHASE_2C_READINESS_PLAN.md) includes command boundaries.

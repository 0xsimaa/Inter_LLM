# Isolation and gVisor readiness

**Execution blocked.** The target runtime is rootless Docker with gVisor `runsc` using systrap. The observed installation has RootlessKit and runc. The session found no `runsc` executable, matching Arch index entry or containerd gVisor shim in the inspected paths. Live registration on the system daemon is unknown and would confer no qualification on a different daemon.

## Options

| Candidate | Isolation and residual authority | Decision |
| --- | --- | --- |
| Rootless Docker with runc | User namespaces reduce host UID authority. A workload still uses the host kernel directly. The runner retains control of its private daemon. | Insufficient for project execution. Installed runc is a package dependency and baseline observation. |
| Rootless Docker with gVisor | A userspace kernel mediates workload operations. The runtime, file service, runner, kernel interfaces and configured mounts remain in the trusted boundary. Additional emulation can affect compatibility and resource usage. | Preferred candidate subject to exact release and effective enforcement evidence. |
| Firecracker or dedicated VM | Separate guest kernel and bounded guest disk, with additional KVM, monitor, boot image and host IPC responsibilities. Host memory and operational complexity increase. | Separate architecture and capacity review only. KVM module visibility cannot establish usable virtualization alongside other virtualization services. |

Systrap is a candidate for syscall mediation without relying on VM acceleration. Its platform, flags, rootless compatibility and performance require current upstream confirmation. The local online lookup failed. Review the [installation guide](https://gvisor.dev/docs/user_guide/install/), [platform documentation](https://gvisor.dev/docs/user_guide/platforms/), [Docker adapter](https://gvisor.dev/docs/user_guide/quick_start/docker/) and [compatibility guide](https://gvisor.dev/docs/user_guide/compatibility/) before selecting artifacts.

## Qualification matrix

| Boundary | Required evidence from an approved future fixture | Block on |
| --- | --- | --- |
| Release and registration | Record architecture, signed digests, build identity, exact Docker/RootlessKit/runsc versions and selected adapter. Check root-owned runtime path and flags, worker-only registration and explicit job runtime. Correlate job ID with runtime process evidence. | Unknown adapter, wrong daemon, unexpected executable, default or override, missing runtime evidence |
| User namespace | Confirm mapping helpers operate under the dedicated identity, root maps to the worker and the workload runs with the intended unprivileged ID. Verify capabilities and no-new-privileges. | Unmapped IDs, initial host user namespace or additional authority |
| Filesystems | Verify snapshot import via file records, immutable root, private temporary storage, deterministic diffs and handling of executable files. Confirm storage and inode ceilings on the actual backing store. | Host binds, management sockets, device access, unsupported file semantics or silent quota loss |
| CPU | Reconcile runtime and sandbox CPU usage against the effective cgroup path, quota and elapsed time. | Uncharged runtime descendants or uncontrolled host CPU use |
| Memory | Include runtime processes, file cache and temporary files in peak measurements. Observe parent and child memory and OOM events. | Peak exceeds the bounded envelope or hides work in sibling scopes |
| PIDs and descriptors | Compare host cgroup task counts with guest process and thread counts. Verify guest limits independently because userspace implementations can represent guest tasks differently. Check file descriptor limits. | Guest or host budget unenforced, incompatible runtime overhead |
| Network | Require outer offline namespace, per-job network none and confirmed runtime network behavior. Inventory both address families, routes, resolver configuration and host publications. | Shared host interfaces, reachable service paths, external resolution, management endpoints or egress |
| Syscall and mandatory policy | Confirm the enforcement point for runtime and guest seccomp filters and active mandatory policy for the intended subjects. Record policy digests and kernel status. | Unconfined runtime, inactive required policy or a flag accepted without effect |
| Development workloads | Use a benign fixed fixture for file operations, Git comparison, Python and Go tests, Node build, temporary executables, signals and offline package use. Validate tool result and output bounds per profile. | Unsupported operations or a requirement to relax isolation |
| Cleanup | Observe termination, cancellation, interrupted startup, expiry and restart. Reconcile jobs, runtime helpers, mounts, cgroups, snapshots and charged storage. | Orphan, unknown state, residual files accessible to later work or uncertain release of resources |

## Runtime decision

The [runtime policy](../../config/phase-2b/runtime-policy.example) keeps `dispatch_enabled` false. `worker` and `endpoint` pin the authority. `require_rootless`, `runtime`, `platform` and a null `fallback` describe the only candidate. `allow_system_daemon` and `allow_remote_fetch` deny alternate control and network paths. `require_seccomp` and `require_mandatory_access_control` are independent prerequisites. The operator must approve a new release profile after all enforcement observations pass.

The `job` object describes the runner policy. Translate private namespace values using the verified Engine API and inspect effective settings. `userns=daemon-rootless` means inheriting the verified rootless mapping. The remaining job fields and their threats appear in the [control blueprint](SECURITY_CONTROL_BLUEPRINT.md).

Refuse dispatch before processing input if evidence is stale, unavailable or inconsistent. Quarantine a running task if a mismatch appears after launch. Stop it and record its last confirmed state. A runtime failure requires a new review. A successful gVisor launch alone cannot confer authorization to process a repository.

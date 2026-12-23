# Separate rootless Docker engine

**Static feasibility only.** Docker 29.10.2 exposes a rootless launch option and accepted the example with `--validate`. RootlessKit 3.4.0 is present. The Docker API, storage backend, daemon service, network isolation and runtime combination have yet to be qualified.

## Evidence and decisions

| Evidence class | Result |
| --- | --- |
| Installed documentation | RootlessKit's README describes subordinate mappings and exposes the network and port driver choices. The installed systemd resource-control manual describes delegation. Docker's local CLI documents daemon endpoints and job limits. |
| Upstream compatibility | Vendor sites were unreachable on 23 December 2026. Verify exact Docker, RootlessKit, gVisor and kernel combinations against the [source review](SUPPLY_CHAIN_VERIFICATION.md). |
| Package availability | The local Chaotic-AUR entry for Docker Rootless Extras 29.10.2-1 declares Docker ≥ 1:29.5.0 and RootlessKit ≥ 3.0.0. Installed versions satisfy those metadata constraints. The package's authenticity remains unresolved. |
| Required software | The proposed service requires the verified `dockerd-rootless.sh` launcher and its compatible helpers. A named package is one delivery option. The setup utility is unnecessary for this manually reviewed service design. The daemon binary alone supplies insufficient launch orchestration. |
| Actual runtime | A successful start and a resource-limited gVisor job are separate acceptance events. Both remain outstanding. |

## Authority and coexistence

Run the worker daemon in the dedicated user manager. Use the separately scoped runner as its only client. At startup the runner resolves the expected socket below a pinned worker runtime directory, checks type, owner, mode, ACLs, peer credentials, endpoint and daemon identity, then verifies the effective rootless security option, server version, cgroup driver, daemon data root, registered runtime and release digest. Reject any mismatch. Use a fixed API transport with no endpoint discovery, context lookup, TCP proxy or client-provided runtime overrides. Never mount the socket into a container.

Use separate daemon configuration, containerd state, image store, runtime directory, PID file, lock files and logs. Verify the launched engine's managed containerd socket and snapshotter roots. Reject any resolution to the existing system daemon, its data, a shared containerd instance or its image store. Keep the operator's Docker client context independent. The existing system daemon controls its own workloads throughout.

The API submits scoped typed requests over separate authenticated IPC. The worker accepts file records for one selected project, creates disposable jobs and returns bounded observations. A separate project-specific publisher handles approved writes. The [identity design](WORKER_IDENTITY_DESIGN.md) specifies host access.

## Template contract

The examples are inert inputs for review. Future release tooling must authenticate the release, validate every token, reject unknown fields, render the verified numeric worker UID and separately authorize activation. An unresolved token, unsupported launcher variable, missing binary or unqualified runtime blocks startup. Do not launch a daemon directly from an example.

### Daemon settings

[daemon.json.example](../../config/phase-2b/daemon.json.example) uses native Docker keys. The label keeps the stage warning valid JSON. A released configuration needs a reviewed release identifier.

| Field | Purpose and acceptance condition |
| --- | --- |
| `hosts`, `group` | Sole private Unix socket below `/run/user/@WORKER_UID@/interllm`. Namespace group 0 must map to the private worker GID. Verify numeric group resolution, actual socket mode and traversal. |
| `rootless` | Request rootless operation explicitly. Verify launcher handling of duplicate CLI flags and abort on any conflict. |
| `data-root`, `exec-root`, `pidfile` | Persistent private engine data, volatile execution state and unique PID file. Verify effective containerd storage too. |
| `exec-opts` | Require the systemd cgroup driver. Check user-bus access and real job limits after startup. |
| `default-runtime` and `runtimes.runsc.path` | Select an operator-protected absolute gVisor binary. Docker can retain built-in runtimes. The runner must deny overrides and withhold dispatch if the release is unverified. |
| `runtimeArgs` | Candidate systrap, offline network and rootless flags. Verify the specific runsc version accepts and honors each argument through Docker's runtime adapter. Missing support blocks execution. |
| `bridge`, `iptables`, `ip6tables` | Disable default bridge creation and worker manipulation of packet filters. These switches alone provide no traffic isolation. Require separate offline namespaces. |
| `ip-forward`, `ip-masq`, `userland-proxy` | Suppress forwarding, masquerade and port proxy setup. Reject jobs that request publication or attach networks. |
| `no-new-privileges` | Additional daemon default for child containers. Apply and verify per job. |
| `live-restore` | Disable implicit survival of daemon shutdown. The runner must still reconcile orphaned processes. |
| `log-driver` | Disable Docker's persistent job output logging. Collect bounded stdout and stderr over attach before startup and store sanitized events in the independent ledger. |

### User unit and environment

[worker.service.example](../../config/phase-2b/worker.service.example) targets a per-user manager. [worker.env.example](../../config/phase-2b/worker.env.example) contains literal daemon-launch values. Confirm the selected launcher consumes both. Its behavior must be tested in the real service context.

| Setting | Purpose |
| --- | --- |
| `Description`, `ConditionUser`, `ConditionPathExists` | Identify this worker, limit startup to its account and require the reviewed daemon configuration. |
| `Type=simple`, `ExecCondition` | The example always skips launch through the false condition. Process creation alone gives no readiness signal. An approved release requires a reviewed preflight executable and positive identity, runtime and policy evidence. |
| `EnvironmentFile`, `ExecStart` | Use an administrator-controlled file and a fixed launcher. `env -i` starts the target with a minimal environment. `HOME`, `USER`, `LOGNAME` and `PATH` supply identity and binary lookup. `XDG_RUNTIME_DIR` and `DBUS_SESSION_BUS_ADDRESS` select the private manager. Verify the effective unit environment including manager overrides before invoking any executable. |
| `DOCKERD_ROOTLESS_ROOTLESSKIT_NET` and `DOCKERD_ROOTLESS_ROOTLESSKIT_PORT_DRIVER` | Request no worker uplink and no port driver. RootlessKit advertises both `none` values. Unverified support in the missing Docker launcher is a blocker. |
| `RuntimeDirectory`, `RuntimeDirectoryMode`, `UMask` | Create volatile state under the worker runtime root, restrict directory access to the owner and mask new group/other access by default. Confirm the socket's final mode. |
| `Delegate` | Require CPU, memory and PID controllers for descendant cgroups. Use the dedicated identity's effective user manager. |
| `CPUQuota`, `MemoryMax`, `MemorySwapMax`, `TasksMax` | Proposed service ceilings for the daemon and descendants. Verify all related job scopes against the [resource policy](RESOURCE_GOVERNANCE.md). |
| `Restart`, `KillMode`, `TimeoutStopSec` | Avoid restart loops, target the service control group on stop and bound engine shutdown at 20 seconds. Verify separate runtime scopes and jobs independently. |

Applying a service-wide privilege filter that suppresses mapping helpers could reproduce the preflight failure. Keep the existing host policy and verify launcher compatibility under it. Job controls are mandatory after bootstrap.

## Network, storage and capacity

Earlier operator observations included port conflicts. Netlink access was denied at recheck. The session's empty tables cannot determine current listener ownership. Inspect the live Docker address pools, virtual network ranges and routes privately before deployment. The worker needs zero host ports, external DNS, bridge routes or host network sharing. Even with an offline worker, verify IPv4/IPv6 interfaces, loopback isolation and absence of port publications. Future API and model ports remain private. Recheck the proposed loopback TLS port before any ingress decision.

Use a compatible independent filesystem for the data directory. Qualify native rootless overlay or the selected snapshotter first. Consider fuse-overlayfs only after reviewing its driver requirements and host device implications. A driver that needs exposing devices to jobs is unacceptable. Require hard, measured byte and inode limits across all stores. The observed ext4 mount provides insufficient quota evidence. See [filesystem design](WORKER_FILESYSTEM_DESIGN.md).

A single successful syntax check cannot establish any of these runtime properties. Follow the [commissioning gates](PHASE_2C_READINESS_PLAN.md).

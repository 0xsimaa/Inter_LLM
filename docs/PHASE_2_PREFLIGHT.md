# Phase 2 local pilot · preflight report

**Stopped at the mandatory isolation gate** · 22 December 2026, 18:03–18:04 PKT. Phase 2 remains incomplete. The only project change is this report. Installed components, launched services, container jobs, published ports and modifications to existing host configuration all total zero.

## Decisive result

An empty user namespace check succeeded. The network-disabled RootlessKit check then failed during subordinate ID mapping, before the test process could start.

```console
$ unshare --user -- /usr/bin/true
$ timeout 10s rootlesskit --net=none --pidns --utsns --ipcns /usr/bin/true
[rootlesskit:parent] error: failed to setup UID/GID map: newuidmap 10 [0 1000 1 1 100000 65536] failed: newuidmap: Could not set caps
: exit status 1
```

The current session exposes a single mapped UID and GID, an empty capability bounding set, `NoNewPrivs=1`, a `nosuid` mount for the mapping helpers and read-only cgroup v2. It cannot establish the required worker identity mapping or configure a new worker's resource controls here. This finding applies to the managed session. Compatibility on the host under a dedicated worker identity remains open.

The session account has 65,536 subordinate UIDs and GIDs. Both mapping helpers carry their expected file capabilities. The installed daemon binary lists a rootless option. The checked locations lacked a rootless daemon socket, Docker rootless setup scripts and gVisor's `runsc`. Runtime registration and effective gVisor enforcement remain unverified. The isolation requirement ruled out using the existing system daemon for task execution.

## Inventory and observations

| Check | Result |
| --- | --- |
| Platform | Linux 7.3.9-arch1-1, x86-64. Session detected as `container-other`. |
| Installed software | Docker client and daemon binary 29.10.2, Compose 5.8.1, containerd 2.4.3, runc 1.6.1, RootlessKit package 3.4.0-1, libseccomp 2.6.2, SQLite 3.55.0 |
| Daemon configuration | Packaged unit uses socket activation, containerd and `Delegate=yes`. Packaged socket mode 0660, group docker. No daemon JSON or unit override found at the checked standard locations. Effective server configuration remains unknown. |
| Existing services | Docker, SSH and VMware networking enabled. Populated system cgroups for those three and containerd. Ten populated Docker scopes and five Docker-style bridge interfaces. |
| Containers and networks | Docker API denied read access to server info, container list and network list. Counts from cgroups and interfaces cannot establish names, port mappings or subnets. |
| Ports and exposure | Netlink and system and user service buses denied access. Socket tables were empty inside the isolated session. Actual host conflicts on TCP 8443, 8000 and 8080 remain unresolved. The pilot opened zero listeners. |
| Resource enforcement | CPU, memory and PID controllers visible in the systemd user slice. Per-worker limits and storage quotas unverified. AppArmor inactive. |
| Memory and storage | 15.39 GiB RAM, approximately 4.3–4.64 GiB available during preflight, zero swap. 272.61 GiB available on the ext4 project filesystem. |
| CPU | 32.3% aggregate busy over a one-second system sample. This includes existing workloads. |
| Local inference | llama.cpp server and benchmark tools absent from the checked paths. Both model trials deferred. Available memory was below the proposed 4.75 GiB cold-start budget for 1.5B inference with control services and host reserve. |
| Application | FastAPI and Uvicorn unavailable in the inspected Python environment. SQLite library present. API, WAL database, runner, private networks and snapshot workflow pending. |

The 4.75 GiB threshold is a planning estimate from the [hardware assessment](HARDWARE.md#model-and-memory-decision). Model throughput, pilot RAM and CPU consumption, sandbox isolation, network behavior, snapshot integrity, audit events and a complete task all remain unmeasured. No task ran. There is no pilot process to start or stop.

## Proposed changes for a future host-capable session

These changes are conditional on completing the host inventory and reviewing any required system-wide changes.

| Area | Proposed effect and boundary |
| --- | --- |
| Worker identity | Use a dedicated non-login worker identity with its own subordinate UID/GID allocation, private data directory and delegated CPU, memory and PID controllers. Document the exact account, ranges and any required system file changes before provisioning. |
| Worker runtime | Provision verified rootless Docker tooling and a pinned gVisor runtime for that worker alone. Register the runtime only with the dedicated daemon. Require a private Unix socket accessible only to the runner. |
| Storage | Use bounded task filesystems with enforceable byte and inode limits, per-task temporary storage and a reserved recovery budget. Record any required filesystem configuration separately for approval. |
| Pilot services | Keep Compose configuration, private networks, SQLite WAL, model weights and project settings local to the pilot. Reserve a loopback interface only after confirming host port ownership. |
| Existing services and security settings | Preserve existing Docker workloads, SSH, VMware, firewall, kernel, swap and session security controls. Any necessary system-wide change requires a separate explanation and approval. |

## Conditions for resuming

1. Obtain a host-side inventory from an authorized operator or a host-capable session. Confirm existing services, listener ownership, container publications, network ranges and effective daemon configuration. Keep administrative inspection separate from the application.
2. Verify the network-disabled RootlessKit check under the intended worker identity and confirm cgroup delegation. Qualify a verified `runsc` build with the dedicated rootless daemon. Keep the gate closed if either control fails.
3. Check current memory immediately before benchmarking. Start with 1.5B only when the measured budget allows it. Reassess memory before considering 3B.

The public deployment and Phase 3 gates remain in effect. Operational start and stop commands depend on a provisioned and verified pilot.

## Command record

The following groups summarize the commands executed during preflight. Output filters and formatting are abbreviated. The two namespace checks above are exact.

| Purpose | Commands and inputs |
| --- | --- |
| Workspace and time | `date -Iseconds`, `pwd`, `ls -la`, `rg --files` for project files and instructions, `git status --short --branch`, `sed -n '1,24p' docs/IMPLEMENTATION_PLAN.md` |
| Host resources | `uname -srm`, `systemd-detect-virt`, `free -h`, `df -hT . /tmp`, `rg` on procfs memory and session status. Python standard library sampled memory, disk availability and CPU time counters. |
| Service visibility | `systemctl list-units --type=service --state=running`, `systemctl --user is-active docker.service`, `systemctl --root=/ list-unit-files --state=enabled`, `ss -H -lntu`. Python read cgroup events, interface counts and local socket tables. |
| Docker | `docker --version`, `dockerd --version`, `docker compose version`, `docker context ls`, `dockerd --help`. Read-only `docker -H unix:///var/run/docker.sock` requests for `info`, `ps -a` and `network ls`. Read packaged unit directives and checked standard configuration paths. |
| Runtime prerequisites | `rootlesskit --version`, `rootlesskit --help`, `which`, `pacman -Q`, `rg --files`, `stat`, `ls`, `getcap`, `findmnt`, `cat` and `rg` for UID/GID maps, cgroups, capabilities, namespaces and active security controls. Read the installed `newuidmap` manual with `gzip -cd`. |
| Dependencies | Python `importlib.util.find_spec` and `sqlite3.sqlite_version`. Online vendor documentation requests returned HTTP 404 from the research service. |

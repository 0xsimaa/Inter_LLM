# Hardware and runtime assessment

**Inspection window** · 22 December 2026, 16:56–17:06 PKT (UTC+05:00). Observations come from a restricted session on the target machine. Hardware, kernel, disk and system cgroup data were visible. Process, network, device and daemon visibility were limited.

## Host inventory

| Area | Observed | Design consequence |
| --- | --- | --- |
| CPU | Intel Core i7-8665U at 1.90 GHz nominal, 4 physical cores, 8 logical CPUs, all 8 available to this session. AVX2, FMA and VT-x present | Start with 3 inference threads, 1 concurrent request and 1 job. Benchmark sustained performance on this laptop. |
| RAM | 15.39 GiB total. Samples of `MemAvailable` ranged from 4.62 to 5.37 GiB. Swap total 0 | Admit work using current headroom. An isolated small-model trial is the first candidate. |
| Graphics | Intel UHD Graphics 620 integrated graphics only in PCI inventory. Shared system memory. Dedicated VRAM unavailable. NVIDIA driver query failed and GPU device nodes were unavailable in the session | Budget zero dedicated VRAM and use CPU inference. |
| Disk | 512.11 GB NVMe SSD (476.9 GiB). Project and root share an ext4 filesystem of 467.40 GiB with about 273 GiB available. Temporary directory uses tmpfs | Capacity appears sufficient for a pilot. Account for memory-backed scratch. Verify hard byte and inode limits on the chosen backing store. |
| OS | HyprFlux Linux, Arch rolling, x86-64, kernel `7.3.9-arch1-1`, systemd 262.2 | Use Linux-specific descriptor and cgroup controls. Recheck after rolling upgrades. |
| Docker | CLI and installed daemon binary 29.10.2, Compose 5.8.1, containerd 2.4.3, runc 1.6.1 | Server API request returned permission denied. Running server version, runtime selection, daemon security options and published ports remain unverified. |
| Kernel controls | cgroup v2 with CPU, memory and PID controllers visible in the user slice. User, PID and network namespaces and seccomp filters enabled in kernel config. libseccomp 2.6.2 | Verify the dedicated worker's actual controller delegation and effective limits. |
| AppArmor | Compiled into the kernel, runtime flag `N`, absent from active LSM list | AppArmor is inactive. Require a recorded confinement decision before public use. |
| Rootless support | RootlessKit 3.4.0 and UID/GID map helpers present. Session account has 65,536 subordinate UIDs and GIDs. Rootless Docker socket and setup helper absent from the checked locations | A separate worker account needs its own mappings and verified daemon. Existing account settings provide preliminary evidence only. |
| Stronger isolation | KVM modules and sysfs device entry visible. Session lacks access to a KVM device node. `runsc` and Firecracker absent from PATH | Qualify gVisor with the intended daemon and limits. VM feasibility needs a host-side KVM and capacity check. |

## Workspace and development tools

The initial workspace contained only restricted metadata directories. The file inventory found zero project files, manifests or configuration. Git could not resolve a work tree. Phase 1 creates review documents in that directory. Implementation should recheck the workspace before adding service files.

| Tool group | Inventory |
| --- | --- |
| Python and storage | Python 3.14.10, uv 0.14.0, SQLite 3.55.0 |
| Web | Node.js 26.15.1, npm 12.2.3 |
| Development | Git 2.56.1, Go 1.27.5, Rust 1.100.1, GCC 16.2.1, GNU Make 4.4.1, CMake 4.5.2 |
| Unavailable in PATH | Ollama, llama.cpp CLI/server/benchmark, Caddy, Nginx, Traefik, PostgreSQL client, Redis and Valkey servers |

Installed tool versions describe the host. Later builds should select compatible pinned images and dependencies. Inference speed, memory peaks and model quality remain unmeasured.

## Services and ports

Docker and SSH service units were enabled. System cgroups for Docker, containerd, SSH and VMware networking contained processes. Ten Docker scopes were populated at inspection. Existing workloads must be accounted for when assigning networks, storage and resources. SSH reachability from the internet is unknown.

The session denied netlink socket inspection, access to the system service bus and the Docker API. The session's own socket tables contained zero visible listeners. **Host port availability is unresolved.** Treat the following as proposals pending host-side verification.

| Port | Intended use | Before starting services |
| --- | --- | --- |
| TCP 8443 | Loopback-only TLS commissioning | Check IPv4 and IPv6 listeners and existing published container ports. |
| TCP 443 | Future public HTTPS | Confirm ownership, routing, certificate plan and firewall policy. This requires a separate deployment decision. |
| TCP 8000 and 8080 | API and inference on separate private bridges | Keep both unpublished. Confirm distinct bridge ranges and service bindings. |
| TCP 80, 3000, 5173, 5432, 6379 and 11434 | Common development and alternative-service ports | The selected design requires zero host bindings on these ports. Inventory existing publications separately. |

Before provisioning, record the actual host listener inventory, running Docker version and network ranges, worker identity, cgroup delegation, storage enforcement and applicable firewall rules. Leave existing services under their current owners. Resolve conflicts by changing proposed local bindings or network ranges.

## Model and memory decision

Start with llama.cpp, an operator-selected local GGUF file, CPU execution, one slot, 3 threads and a 4,096-token context. Try **Qwen2.5-Coder-1.5B-Instruct Q4_K_M** for a low-cost protocol check. Evaluate **Qwen2.5-Coder-3B-Instruct Q4_K_M** as the preferred coding candidate when capacity permits. The smaller model's ability to follow multi-step tool instructions needs measurement. Defer a 7B–8B trial until smaller candidates have measured peaks and quality scores.

These are **cold-start planning budgets**, expressed in GiB. They include a 2 GiB host reserve, 0.75 GiB for the control services and runner, and a 1.50 GiB job allowance comprising 1 GiB for the job including scratch and 0.50 GiB for runtime overhead. The model ceiling includes weights, context cache and transient inference allocations.

| Trial | Model ceiling | Inference with control services and reserve | With one concurrent job |
| --- | ---: | ---: | ---: |
| 1.5B Q4_K_M | 2.00 | 4.75 | 6.25 |
| 3B Q4_K_M | 3.00 | 5.75 | 7.25 |

Observed headroom crossed even the smaller inference-only threshold. Re-read available memory immediately before each trial. For warm services, reserve the incremental peak still to be allocated plus the host reserve, counting resident allocations once. Defer admission when capacity is insufficient. Increase budgets if measured peaks require it. A VM worker needs a new budget.

After review, benchmark cold load and repeated warm runs on the same small repository fixture. Record first-token latency, tokens per second, peak cgroup memory, minimum host headroom, structured proposal validity, correct file selection, final diff accuracy and test outcomes. Compare at equal context and thread counts. Choose the smallest model that completes the agreed tasks within the limits and correctly reports a failing check.

## Evidence and open checks

Local evidence came from CPU affinity and topology, PCI inventory, memory snapshots, block and filesystem metadata, package versions, system cgroups, kernel configuration, and read-only Docker and Compose version checks. The installed Docker run, systemd resource-control and Git diff manuals and Linux `openat2` headers supplied local interface references.

Online documentation was unreachable during review. Before selecting release artifacts, verify licensing for the intended use, official model availability, digests, template and structured output support, and Docker/runtime compatibility. The links below are verification targets.

- [Qwen 1.5B model card](https://huggingface.co/Qwen/Qwen2.5-Coder-1.5B-Instruct) · [Qwen 3B model card](https://huggingface.co/Qwen/Qwen2.5-Coder-3B-Instruct) · [llama.cpp server](https://github.com/ggml-org/llama.cpp/tree/master/tools/server)
- [Docker rootless mode](https://docs.docker.com/engine/security/rootless/) · [Docker resource constraints](https://docs.docker.com/engine/containers/resource_constraints/) · [gVisor Docker integration](https://gvisor.dev/docs/user_guide/quick_start/docker/) · [Firecracker project](https://github.com/firecracker-microvm/firecracker)

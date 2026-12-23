# Hardware and runtime assessment

This public summary preserves the sizing assumptions and decisions from the local pilot. Keep exact hardware identifiers, OS builds, system inventory, account mappings and raw diagnostic output in operator-controlled records.

## Host inventory

| Area | Reference profile and decision |
| --- | --- |
| Compute | CPU-only x86-64 laptop, four cores and eight threads. Start with three inference threads, one slot and one task. Budget zero dedicated VRAM. |
| Memory | 16 GB class with other active workloads and limited free capacity. The assessed headroom fell below the smallest cold-start allowance. Retest at admission. |
| Storage | Local solid-state storage with adequate nominal capacity. Require enforceable byte and inode limits including engine metadata and temporary storage. |
| Isolation | Linux with user namespaces, cgroup v2, CPU, memory and PID controllers. Verify effective delegation, subordinate mappings, syscall policy and mandatory confinement for the worker. |
| Workloads | Other services share resources. Provisioning requires a dedicated daemon and identity. Use a host-side inventory before choosing addresses or allocating space. |

## Services and ports

The worker design uses private Unix sockets and offline jobs. Check IPv4 and IPv6 listeners, existing container publications, routes, bridges, VPN and virtual machine ranges on the actual deployment host. The [network design](../ARCHITECTURE.md) names proposed endpoints. Every future binding needs an independent ownership and reachability check. Keep existing workloads under their current owners.

## Model and memory decision

Try Qwen2.5-Coder-1.5B-Instruct Q4_K_M first. Consider the 3B variant after measuring headroom and task quality. Pin a licensed local GGUF, tokenizer, chat template and engine version. Use a 4,096-token context and reserve 512 tokens for output.

The cold-start budget uses a 2 GiB host reserve, 0.75 GiB for the control services and runner and 1.50 GiB for the job and runtime. The inference-only column assumes the worker is cold. A resident engine adds an allowance.

| Trial | Model ceiling | Inference with controls and reserve | With one job |
| --- | ---: | ---: | ---: |
| 1.5B Q4_K_M | 2.00 GiB | 4.75 GiB | 6.25 GiB |
| 3B Q4_K_M | 3.00 GiB | 5.75 GiB | 7.25 GiB |

These estimates require real measurements. Record cold and warm latency, tokens per second, memory peaks, host pressure, valid proposals, diff accuracy and observed test outcomes on a fixed fixture. Verify the ability to report a failed check. The [resource policy](phase-2b/RESOURCE_GOVERNANCE.md) describes admission, single-task scheduling and recovery.

## Evidence and open checks

The initial inspection used CPU, memory, storage and package metadata and system service observations. The execution session restricted daemon and listener visibility. A subsequent host review supported further qualification of rootless prerequisites. [Preflight results](PHASE_2_PREFLIGHT.md) and the [Phase 2B audit](phase-2b/REPOSITORY_AUDIT.md) record the distinction.

Review model terms and release artifacts before selecting a binary or weights. Verification targets include the [1.5B model card](https://huggingface.co/Qwen/Qwen2.5-Coder-1.5B-Instruct), [3B model card](https://huggingface.co/Qwen/Qwen2.5-Coder-3B-Instruct) and [llama.cpp server](https://github.com/ggml-org/llama.cpp/tree/master/tools/server).

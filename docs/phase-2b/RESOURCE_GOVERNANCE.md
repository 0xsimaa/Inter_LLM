# Resource governance and admission

**Decision** · Defer inference and execution at current headroom. Start with a single authorized job or model-only measurement after capacity is demonstrated. Prefer sequential operation for the initial pilot. No benchmark or enforcement result is available.

## Cold-start budget

The [limits example](../../config/phase-2b/resource-limits.example) uses MiB and seconds except where the key explicitly specifies bytes or millicores. Treat all values as review targets. `status` marks an inactive example. Use 4.2 GiB available as the constrained planning scenario with other workloads and no swap. Measure actual headroom at admission.

| Term | MiB | Purpose |
| --- | ---: | --- |
| `host_reserve_mib` | 2048 | Floor for the OS, desktop and unrelated workloads. Increase if observed pressure warrants it. |
| `control_mib` | 768 | Initial aggregate allowance for API, proxy, ledger, runner and snapshot transport. Measure all concurrent helpers. |
| `runtime_mib` | 512 | Incremental worker allowance for the private engine, managed containerd and isolation processes outside the workload charge. |
| `model_mib` | 2048 | First CPU-only 1.5B Q4_K_M trial including weights, cache and transient allocations. A 3B trial has a separate proposed 3072 MiB envelope. |
| `job.memory_mib` | 1024 | Job including charged file cache, memory-backed workspace and temporary data. |

| Cold workload | Minimum available GiB | Difference from baseline |
| --- | ---: | ---: |
| One job, engine and controls, inference unloaded | 4.25 | Short 0.05 |
| 1.5B model and controls, engine absent | 4.75 | Short 0.55 |
| 1.5B model and controls with idle engine budget | 5.25 | Short 1.05 |
| 1.5B model, controls, engine and job | 6.25 | Short 2.05 |
| 3B model, controls, engine and job | 7.25 | Short 3.05 |

The first row is especially close to measurement error. Require sustained headroom with margin and a fresh reading under the admission lock. Check host memory pressure and effective ancestor cgroup ceilings as well as `MemAvailable`. Reject stale or unavailable telemetry. Free disk space alone cannot establish quotas.

## Sequential scheduling

1. Store one active lease globally, with a maximum of one queued task per user and four total. These are `active_tasks`, `queued_per_user` and `queued_total`. Bound requests and cancel expired leases. Queue entries hold metadata only.
2. `admission.mode=sequential` requires an exclusive resource lease for either inference or a workload. Compute incremental peak as the sum of additional allocations still possible within each phase's envelopes. Count each current resident charge once. Keep the host reserve available after that peak. Treat a resident inactive model or daemon as live until independent readings confirm reclamation.
3. Start the smallest qualified model with three CPU threads, one slot, a 4,096-token budget and a 120-second per-turn ceiling. Record time to first token, steady throughput, memory peak, CPU time, policy-conforming proposals and exact fixture result. Requalify a larger model separately.
4. End generation and release the model before execution. Verify memory returns to the required budget by observing the process, cgroup and host. If pressure persists, defer the job. Never force cache eviction or alter swap. Charge unload and reload time to the task.
5. Run a bounded job only after fresh admission. After job completion, verify that all charged runtime and guest processes, mounts and writable data are reclaimed. Reacquire capacity before the next inference turn. Parallel operation requires a new measured budget and review.

## Execution targets

| Configuration | Limit and interpretation | Enforcement evidence |
| --- | --- | --- |
| `cpu_millicores` | 1000, one CPU equivalent, even when several threads run | Verify effective quota divided by period, charged runtime descendants and CPU time. |
| `memory_mib`, `swap_mib` | 1,024 MiB hard limit and 0 additional swap | Require effective memory.max of 1073741824 bytes and memory.swap.max of 0. Docker's combined memory-plus-swap limit must equal memory. A raw Docker swap option of zero can have different semantics. |
| `pids`, `nofile` | 96 tasks including threads, 256 open descriptors per process | Measure cgroup tasks, guest process ceilings and guest descriptor limits. Some compilers and package managers may exceed these limits. |
| `workspace_mib`, `temp_mib`, `shm_mib` | 256, 64 and 32 MiB | Their combined 352 MiB can leave as little as 672 MiB for everything else charged to the job. Check inode caps as well. |
| `snapshot_mib`, `source_entries`, `single_file_mib` | 64 MiB import, 10,000 entries, 2 MiB per file | Enforce while reading, before allocating and after manifest validation. Refuse oversized inputs and unsupported large builds. |
| `persistent_mib` | 512 MiB for one task including staging and recovery | Review the [storage caps](WORKER_FILESYSTEM_DESIGN.md). Cgroup memory controls cannot impose a disk quota. |
| `command_seconds`, `total_seconds` | 90 seconds per command, 1,200 seconds overall including approvals and restarts | Use independent watchdogs and the earliest applicable deadline. Keep cleanup time separately available. |
| `display_bytes`, `terminate_bytes` | Display 32 KiB per call. Terminate at 2 MiB raw aggregate stdout and stderr per call. | Count bytes before decoding or redaction, mark truncation and stop the job at the absolute cap. Limit event storage separately. |

The proposed service ceilings of 150% CPU, 1536 MiB RAM, zero swap and 288 host tasks reserve half a CPU, 512 MiB and 192 additional tasks for runtime overhead relative to one job. These are provisional ceilings. A systemd-managed job can run in a sibling scope. Verify every actual charge and require a bounded common parent or independently enforced equivalent aggregate before admission. Measure the runner outside this envelope within the control budget.

## Failure and recovery

On OOM, pressure, quota exhaustion, lost telemetry or timeout, fence the lease, stop generation and the entire affected job, and record the specific limit and observed peak. Preserve independent cleanup capacity. Inspect memory events, exit reason and remaining descendants. Classify uncertain termination as recovery required. Block new tasks until reconciliation. Repeated limit events require a new workload or capacity review. Never raise a limit in response to model output.

# Phase 2 preflight decision

The initial preflight stopped at the isolation requirement. A user namespace could be created, but the rootless launcher could not establish subordinate identity mappings. The managed execution session restricted privilege acquisition, mapped a single identity and exposed cgroups read-only. These observations apply to that session. They do not determine the capabilities of an independent worker on the physical host.

A later operator assessment confirmed host prerequisites for a possible dedicated identity. Local runtime registration, mandatory confinement, effective cgroup enforcement, quota support, network isolation and actual rootless execution require separate evidence. The available memory was below the proposed [pilot budget](HARDWARE.md#model-and-memory-decision).

## Evidence retained for public review

| Question | Finding |
| --- | --- |
| Was the worker started? | Setup stopped before a usable worker was established. |
| Were jobs or inference benchmarks run? | Both remain deferred. |
| What was inspected? | Local kernel facilities, package metadata, namespace conditions, service visibility and resource headroom. |
| What remains uncertain? | The worker-specific environment, current service bindings, resource enforcement and whether all required isolation layers can work together. |

Keep host-specific command output, identities, network ranges, versions of running services and local paths private. The [Phase 2B design](phase-2b/README.md) preserves the controls, qualification sequence and operator decisions. Provisioning and deployment require separate authorization.

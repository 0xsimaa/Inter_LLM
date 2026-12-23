# Local development agent architecture

**Proposal for review · Phase 1**  
The unit of authorization is one user, one registered project, one task and one immutable source revision. The model proposes actions. FastAPI authorizes them. A dedicated runner executes a fixed set of operations in Docker. Only a project-specific publisher can apply a reviewed change to a real checkout.

## System and network boundaries

```mermaid
flowchart TB
    U["Authenticated browser"] -->|"HTTPS 443 · REST and SSE"| P
    subgraph Host["Local machine"]
        subgraph Control["Control services · Docker Compose"]
            P["Caddy and static React UI"] -->|"app network"| A["FastAPI · sessions, policy and tasks"]
            A --> D[("Private SQLite state and event log")]
            A -->|"inference network · fixed endpoint"| M["llama.cpp · local CPU model"]
            V[("Read-only model weights")] --> M
            A -->|"project socket · read"| I["Project importer"]
            A -->|"project socket · approved apply"| W["Optional publisher"]
        end
        R[("One registered checkout")] -->|"read only"| I
        W -->|"exact reviewed changes"| R
        A -->|"restricted Unix RPC"| B["Dedicated runner service"]
        subgraph Execution["Separate worker identity"]
            B -->|"private engine socket"| E["Dedicated rootless Docker Engine"]
            B --> S[("Quota-limited task snapshots")]
            E -->|"pinned runtime and image"| J["Disposable tool container · gVisor trial"]
        end
    end
```

Arrows show who initiates an operation or supplies data. An authenticated response travels back on the same channel. The browser communicates with one origin. The only Docker client at task time is the runner. The control stack is provisioned separately by an operator.

| Connection | Proposed binding | Enforcement |
| --- | --- | --- |
| Browser to Caddy | Loopback HTTPS on 8443 for commissioning. Only TCP 443 for a separately approved public deployment | Serve built assets, proxy specific API paths, terminate TLS and enforce request and stream limits. Provision certificate renewal outside the agent. |
| Caddy to API | Dedicated internal `app` bridge, port 8000 | Only these two services join. Bind the API listener to its app interface. Trust forwarding headers from the proxy alone. |
| API to model | Separate internal `inference` bridge, port 8080 | Bind to the private interface. Allow the API's fixed generation request only. Deny outbound connections from the model, including the host gateway and external DNS. |
| API to project services | Separate permissioned Unix sockets per project and operation | Pinned endpoints, peer identity, project-scoped grants, bounded data frames. Importer and publisher use Docker networking mode `none`. |
| API to runner | Dedicated Unix socket | Peer credentials and a short-lived, single-use operation grant. Expose task verbs only. |
| Runner to Engine | Private rootless Unix socket under a dedicated service account | Local runner access only. Keep the system daemon outside this control path. |
| Engine to job | Docker attach streams and lifecycle events | Job networking mode `none`. Supply input bytes via stdin and collect bounded output. No job-accessible RPC channel. |

Publish only the edge listener. Keep the database on private local storage. Enforce source, destination and direction at the host and service boundaries, including IPv6, host routes and forwarding. Verify actual reachability after Docker applies its networking rules. An internal bridge by itself provides insufficient evidence of isolation.

## Responsibilities and technology choices

| Component | Responsibility | Choice and rationale |
| --- | --- | --- |
| Ingress and UI | Sign-in, project picker, task timeline, approvals, cancellation, history, diffs and reports | Caddy with a static React, TypeScript and Vite build. Static delivery saves a resident Node server on this laptop. |
| Orchestrator | Authenticate, enforce project membership, validate schemas, schedule runs, manage leases and stream events | FastAPI with strict Pydantic models, one async service and one active task. Avoid host subprocess execution. |
| State and audit | Users, sessions, project grants, tasks, operation decisions, approvals, event sequence and reports | SQLite in WAL mode with one writer, transactions and bounded retention. Revisit PostgreSQL when several writers or hosts become necessary. |
| Inference | Receive the prompt, selected context and tool schemas. Return structured proposals and short public summaries | CPU-only `llama-server` from llama.cpp, local GGUF, one slot. Direct control over threads, context and model files. Keep an adapter for another local engine such as Ollama. |
| Tool gateway | Convert a validated proposal into a policy decision and one typed operation | Inside FastAPI. The runner repeats schema, grant, quota and template checks independently. |
| Runner | Lock the task revision, manage snapshots, create and stop jobs, enforce deadlines, relay observations | Small dedicated Go service using a fixed Docker API client. Its RPC has no fields for engine options, command lines or host paths. |
| Project I/O | Import a selected source tree and optionally publish approved file changes | Hardened, fixed-purpose Docker containers provisioned per registered project. Only these containers see the checkout. |
| Sandbox | Inspect, edit, install approved dependencies, run checks and compute diffs | Short-lived non-root Docker containers with a stronger isolation runtime. One trusted image and entry point per tool family. |

The [hardware assessment](docs/HARDWARE.md) sizes the first trials. The proposed model is Qwen2.5-Coder-3B-Instruct at Q4_K_M after the memory gate passes. A 1.5B variant is the smaller inference trial. Pin engine, weights, tokenizer, chat template, schema version and digest in an operator-controlled profile. Model or endpoint selection by prompt is forbidden. Keep external inference, automatic downloads, plugins, server-side tools and cross-user context reuse disabled.

## Task data flow

```mermaid
sequenceDiagram
    participant U as Browser via Caddy
    participant A as API and policy
    participant P as Project I/O
    participant M as Local model
    participant R as Runner
    participant J as Disposable Docker job
    U->>A: Submit project ID, prompt and idempotency key
    A->>A: Check session, rights, limits and task lease
    A->>P: Request a filtered revision for the selected project
    P-->>A: Bounded file stream and baseline manifest
    A->>R: Initialize snapshot and request structure
    R->>J: Start structure tool with snapshot
    J-->>R: Relative paths and project metadata
    R-->>A: Structured observation and terminal status
    loop While authorized and within budget
        A->>M: Prompt, schemas, relevant files and observations
        M-->>A: Public summary and one proposal or finish request
        A->>A: Validate proposal and record decision
        opt Sensitive operation
            A-->>U: Show exact operation, revision and effect
            U->>A: Approve once or deny
        end
        alt Authorized operation
            A->>R: Send scoped grant and typed arguments
            R->>J: Create fresh job for this revision
            J-->>R: Output and exit status
            R-->>A: Bounded result, resource events and revision
        else Denied operation
            A->>A: Record rejection and withhold execution
        end
        A-->>U: Stream ordered sanitized events
    end
    A->>R: Compare baseline with final candidate in a clean job
    R-->>A: Manifest delta, Git diff and validation evidence
    opt Approved publication to a managed checkout
        U->>A: Confirm reviewed diff with fresh authentication
        A->>P: Submit approved manifest and exact file blobs
        P-->>A: Applied revision or conflict and recovery status
    end
    A->>R: Revoke lease, destroy jobs and release workspace
    R-->>A: Cleanup evidence
    A-->>U: Final status and authorized Markdown or JSON report
```

Each loop iteration loads only the required file ranges and prior results that fit the context budget. Treat repository text, model output and tool results as data. Derive identity, approval, project scope, budgets and completion evidence from server records.

## Repository and Docker isolation

### Enrollment and import

An operator registers a project ID, label, allowed principals, policy version, allowed source paths, command profiles and a dedicated source directory. Only local provisioning handles its canonical host path. The API registry holds opaque connector IDs. The browser must explicitly select an authorized project.

The operator pins a single checkout under a controlled parent. Use a private, non-recursive read-only bind for the importer. Verify root identity at enrollment and each import. Exclude VCS metadata, credentials, local environment files, caches, build outputs and unapproved paths before releasing any bytes. Review the exportable set with the owner. Snapshot eligible working files, including pre-existing edits and eligible untracked files. Reject unsupported entries and unstable reads. Record exclusions and stop on incomplete required input.

Use directory descriptors and `openat2` beneath the pinned root with `RESOLVE_BENEATH`, `RESOLVE_NO_SYMLINKS`, `RESOLVE_NO_MAGICLINKS` and `RESOLVE_NO_XDEV`. Reject absolute paths, parent components, ambiguous encodings, control characters, hard-linked files and special files. Pin parents for creation, replacement and deletion. Recheck types, identities, link counts and hashes on opened objects. Fail closed when these guarantees are unavailable. A prior string canonicalization check cannot secure a later open.

### One task, isolated operations

1. The API relays the authorized stream to the runner. Keep a sealed baseline and a versioned candidate in quota-limited private storage. Use regular-file records with length, relative path, mode and digest, never a repository-supplied archive or mount specification.
2. The runner builds a job from a pinned, preloaded image and immutable execution template. Supply only that task's approved snapshot into a bounded private workspace. Keep host checkouts, other jobs, model weights and management sockets outside the container.
3. Use a numeric non-root UID and GID, private namespaces, a read-only root, dropped capabilities, `no-new-privileges`, restrictive seccomp, an AppArmor profile where active, minimal runtime devices and size-limited temporary filesystems. Require verified CPU, memory, process, storage and time limits. Reject privileged mode, host namespace sharing, added devices, extra mounts, published ports and runtime overrides.
4. Only a dedicated edit tool can propose file records for the next candidate. The runner checks the complete delta against the authorized operation and expected prior hashes. Advance the revision with compare-and-swap. Tests, builds and dependency scripts can execute repository code. Run them on disposable copies and discard their writes. Treat their output solely as observations.
5. Verify checks on the final candidate. Produce a diff in a clean, offline container. Stop and remove each job and its temporary data. Optional persistence retains only quota-limited file snapshots keyed by owner, project, base revision and policy, with expiry and reauthorization on resume.

Prefer a dedicated rootless worker daemon with gVisor `runsc` if the runtime, syscall controls and resource enforcement work together. Rootless mode reduces daemon authority. gVisor adds a system-call mediation layer. Compatibility on this host is an open decision. If the combination fails qualification, require a separate review of Docker inside a dedicated KVM worker VM with a bounded data channel and isolated disk. Firecracker is a candidate for that design. Keep ordinary shared-kernel Docker outside the public execution profile.

### Publication and recovery

The default deliverable for an edit is a staged, reviewable diff. Projects that opt into write-back get a separate fixed-scope publisher with write access only to that dedicated checkout. The publisher accepts a fresh user-approved manifest for the exact project, base, candidate, paths, prior hashes, new hashes and modes. It validates the approval independently, processes only regular-file operations and never executes project code, Git hooks or patch commands.

Require an exclusively managed checkout for write-back. Lock it, validate the entire base, stage replacements on the same filesystem, journal original bytes and intent, make descriptor-relative atomic replacements and verify the resulting manifest. A sequence of file renames is only atomic per file. On failure, roll back under the lock and verify recovery. Quarantine uncertain state and block further writes pending reconciliation. A checkout with concurrent external writers is eligible for diff export only.

## Review dependencies

The [threat model](THREAT_MODEL.md) identifies trust assumptions and residual risk. The [security contract](SECURITY.md) defines authorization, approvals and quotas. The [implementation plan](docs/IMPLEMENTATION_PLAN.md) specifies acceptance evidence and the review gates for subsequent work.

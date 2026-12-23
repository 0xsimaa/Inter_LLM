# Security contract for the local agent

This document specifies proposed acceptance criteria. Release decisions require observed enforcement on the target machine. The [threat model](THREAT_MODEL.md) describes the assumptions behind these controls.

## Identity, authorization and browser safety

- Use operator-enrolled accounts and passkeys with a fixed relying party, exact origin, fresh challenge and required user verification. Limit bootstrap and recovery to the local operator. Rotate opaque session IDs at sign-in and privilege changes. Store session hashes server-side. Use a host-only `Secure`, `HttpOnly`, `SameSite=Strict` cookie, a 20-minute idle timeout and an 8-hour absolute lifetime.
- Give each project explicit read, edit, run, approve and publish rights. Require task ownership in addition to current project rights for history, stream, artifacts, cancellation and report export. Recheck grants at dispatch, approval, publication and stream replay. Close streams and revoke active leases on loss of access. Heartbeats cannot extend authentication.
- Use same-origin REST for mutations with a session-bound CSRF token, exact Origin check and idempotency key. Use authenticated, read-only Server-Sent Events with task-scoped sequence IDs. Keep credentials out of URLs. Deny cross-origin access by default.
- Render output, filenames, model summaries and diffs as text. Enforce a restrictive content security policy, disallow framing and remote embedded resources, disable content sniffing and mark private data `no-store`. Serve exports as attachments. Escape Markdown, including embedded HTML, links and code fences.
- Keep service credentials in separate operator-managed files with restrictive permissions and rotation. Pass only the required file to each service. Supply jobs a minimal fixed environment with a temporary home. Use fixed outbound service destinations, parameterized SQL, typed data frames and generic client errors with a correlation ID.

## Tool policy

The model can return one versioned proposal or a finish request per turn. Require exact types, known fields, unique keys, bounded depth and length, valid text, a short public rationale and an operation-specific schema. Reject unknown tools, coercion, ambiguous encodings and extra fields. Limit malformed-response correction to one retry within the same task budget.

The API supplies the principal, project, revision, policy version, attempt ID, expiry and limits. The runner validates the operation digest and consumes the grant once. Record request, decision and outcome separately. Duplicate IDs return the recorded outcome or a pending reconciliation state.

| Operation | Allowed input | Gate and result |
| --- | --- | --- |
| `get_project_structure`, `list_project_files` | Relative directory, bounded depth and cursor | Read grant. Return selected paths and types only. |
| `read_project_file`, `search_project_files` | Relative file and bounded range, or a literal query and approved subtree | Read grant. Return bounded text snippets. |
| `create_project_directory`, `create_project_file` | Relative path, expected absence, content for files and reason | Edit grant. Stage only the authorized addition. Track empty directories in the manifest. |
| `modify_project_file` | Relative file, prior digest, bounded replacement and reason | Edit grant. Changes to protected files require fresh approval. |
| `delete_project_file` | One relative file, prior digest and reason | Edit grant plus explicit approval. Exclude recursive operations. |
| `execute_project_command` | Project-approved profile ID and enumerated working-directory ID | Run grant. Runner chooses the executable, fixed argument vector, environment, image and limits. Return a command ID. |
| `install_dependencies` | Approved package profile, lockfile digest and offline bundle ID | Run grant plus fresh approval. Install in the disposable job using verified local artifacts. |
| `get_command_output`, `get_test_results` | Current task's command ID and bounded cursor | Read grant. Return observed status, output and truncation flags. |
| `get_git_diff` | Current candidate and optional approved path filter | Read grant. Compare against the sealed baseline in a clean container. |

File and directory changes advance only the candidate. Treat configuration, dependency manifests, lockfiles, automation, tests and executable-mode changes as protected. Require approval for protected additions as well as overwrites. Deny VCS internals, history rewrites, host paths, free-form shell strings, custom executables, arbitrary environment changes, user-selected URLs, runtime flags and management operations. Approval cannot override a hard denial.

Use fixed test, lint and build profiles from trusted configuration. Commands can still run arbitrary project code inside their isolated copy. Prepare approved, digest-locked dependencies inside each consuming job or from a sealed per-task bundle. Keep networked commands and external fetches disabled. Enabling a future fetch service requires a separate policy review, restricted destinations, artifact verification and approval for each request.

## Approval and publication

Show the reviewer the project, revision, action, affected paths, exact diff or package manifest, rationale, impact and expiry. A fresh passkey assertion must bind a server challenge to a single canonical action digest, user, task, project, base, candidate, policy, nonce and deadline. Reject expired, denied, reused or changed requests. Any revision change invalidates earlier approvals for that revision.

Publication requires a separate publish grant and confirmation of the full final delta. The publisher verifies the assertion using locally provisioned reviewer keys and policy, recomputes the digest and records the nonce before writing. Keep a durable operation receipt to resolve uncertain outcomes. Require an exclusive writer and recovery journal as defined in the [publication protocol](ARCHITECTURE.md#publication-and-recovery).

## Initial budgets

These are proposed ceilings for a measured pilot. Reject work if the required controls or capacity are unavailable.

| Scope | Limit | Enforcement |
| --- | --- | --- |
| Ingress | 64 KiB JSON body, 8 KiB prompt, 5 sign-in attempts per 10 minutes per account and source, 6 task requests per hour per user | Edge and API. Reject excess before scheduling. |
| Scheduler | 1 active task globally, 1 queued per user, 4 queued globally, 2 event streams per user | Transactional leases, per-project writer lock and queue expiry |
| Task | 20 minutes including waits, 5 minutes per approval, 16 model turns, 12 requested tool calls including rejections | Absolute deadline and monotonic elapsed-time checks. Reserve cleanup capacity separately. |
| Model | 1 slot, 3 CPU threads, 4,096 total tokens with 512 reserved for output, 120 seconds per turn | Profile-specific memory ceiling, token counting and cancellation of generation |
| Job | 1 CPU, 1,024 MiB RAM with zero additional swap, 96 tasks including threads, 256 file descriptors per process | Effective cgroup limits plus process limits. Check usage and termination events. |
| Workspace | 64 MiB selected source, 10,000 entries, 2 MiB per file, 256 MiB work, 64 MiB temporary space, 32 MiB shared memory | Count bytes and entries before admission. Bound tmpfs bytes and inodes within the job memory budget. |
| Time and output | 10 seconds per file/query tool, 30 seconds per diff, 90 seconds per command/install, 32 KiB displayed output per call, 1,024 tokens per model observation | Enforce the shortest remaining deadline. Flag truncation. Stop runaway streams at a 2 MiB raw output cap. |
| Durable storage | 512 MiB snapshot storage per active task, 8 MiB full diff, 2 MiB events per task, 30-day report expiry, 24-hour opt-in snapshot expiry | Dedicated size-limited storage, global quota, bounded logs and reserved recovery space. Refuse publication if full evidence cannot be retained. |

The complete diff has a separate protected artifact budget. The tool and UI receive paged views. Limit input and output even for failed operations. A task cannot increase its own budget. Requalify controls after runtime, policy, model, image or kernel changes.

## Cancellation and failure

Persist cancellation, revoke the task lease and pending approvals, stop inference and signal the runner immediately. Allow up to two seconds for graceful job termination, then force-stop the entire container, verify exit and removal, and release temporary storage. The runner enforces its own deadline if the API disconnects. A disconnected browser can reconnect and is distinct from a cancellation request.

Serialize cancellation with publication. Before the publication commit point, abort or recover the journal. After a verified commit, report the already applied changes. Keep uncertain jobs in cleanup or recovery status and block affected scheduling until reconciled. On startup reconcile durable leases, publisher receipts, pending approvals and runner-owned jobs before accepting more work.

Audit relative paths, safe reason codes, operation digests, decisions, resource signals, durations and sanitized outcomes. Filter secrets, host identifiers, terminal control characters and internal traces before storage, display or model input. Keep private source artifacts access-controlled separately from logs. If the audit ledger becomes unavailable, halt new operations and preserve cleanup and recovery.

## Responsible reporting and contributions

Keep security reports private. Use an owner-approved private reporting channel once available. If a private channel is unavailable, request one without posting technical details. Include the affected revision, impact and redacted evidence. Keep credentials, personal information, task data, local diagnostic logs and repository contents out of public tickets.

Review changes to templates, release checks and deployment plans independently. Use disposable environments for reviewed contributions. Treat all pull-request code and generated artifacts as untrusted. The [release audit](docs/security/PUBLIC_RELEASE_AUDIT.md) specifies the repository controls required before publication.

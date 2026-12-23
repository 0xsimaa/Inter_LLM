# Implementation plan and review gates

**Current decision** · Review Phase 1 before installing software, acquiring weights, changing services or creating infrastructure. The first implementation milestone is a loopback-only demonstration on an explicitly registered disposable repository. Public deployment requires separate authorization.

## Decisions for review

| Decision | Proposed default | Reason to revisit |
| --- | --- | --- |
| Inference | Local llama.cpp. Measure 1.5B first, then 3B when headroom permits. | License, artifact availability, quality, memory or latency fails the agreed task set. |
| Repository authority | Filtered snapshot, reviewable diff and optional separately approved write-back to an exclusively managed checkout | Projects that require concurrent external edits use export-only delivery. |
| Worker | Dedicated rootless Docker with gVisor qualification | Incompatible controls require review of a dedicated VM worker and its resource budget. |
| Dependencies | Offline, approved, digest-locked bundles | Any external retrieval needs a separate egress design and review. |
| Scale | One running task, SQLite, REST and SSE, static UI | Reassess after measuring multi-user contention, event retention and memory. |

## Phase 2 · Infrastructure

1. Recheck the workspace and real host view. Resolve the [open inventory checks](HARDWARE.md#services-and-ports), verify the model license and source, and agree on a disposable pilot project. Establish a minimum free-space reserve and a hard quota for worker data, logs and recovery records.
2. Create `backend/`, `frontend/`, `sandbox/` and `tests/`. Add `docker-compose.yml` for control services, `.env.example` containing public configuration placeholders, and ignore rules for local secrets, weights, snapshots, databases and logs. Store secrets outside version control.
3. Provision the dedicated runner account, private IPC, worker daemon and isolation runtime separately from the control stack. Verify actual UID mapping, effective cgroup limits, process isolation, syscall enforcement, filesystem quotas, AppArmor decision and network policy. Stop if any mandatory enforcement is unavailable.
4. Pin release identities and commission the model offline. Measure the [trial budgets](HARDWARE.md#model-and-memory-decision). Configure private bridges, Caddy loopback TLS, the FastAPI health endpoint, operator enrollment and private SQLite storage.

**Exit evidence** · Local inference completes with measured headroom, the API can reach only its assigned services, a disposable job starts and terminates with the expected effective policy, and the host listener inventory matches the approved local plan.

## Phase 3 · Tool gateway and repository I/O

Implement the registry, per-project importer, typed tools, runner templates, unit-of-work leases and immutable revision store. Start with structure, scoped text reads and searches. Add staged file and directory changes, fixed command profiles, offline dependencies and a clean diff operation. Implement preconditions, human approvals and the optional journaled publisher. Keep the model out of this milestone's control path.

**Exit evidence** · A deterministic fixture produces the expected edited files, retained pre-existing edits, rejected policy decisions, exact proposed diff and cleanup receipt. A build's scratch edits disappear with its job. Review the gateway surface and effective job specification against the [security contract](../SECURITY.md).

## Phase 4 · Orchestration

Persist task transitions and event sequence numbers transactionally. A typical task moves through queued, importing, thinking, awaiting approval when necessary, executing, validating, reviewing, optional publication, cleanup and a terminal state. Each operation uses an idempotency key and a revision precondition. On restart, reconcile observed jobs and publication receipts before retrying any side effect.

Pass only necessary context to the model. Require structured proposals, bound retries and enforce absolute time, turn and tool limits. Run cancellation and lease expiry through the same cleanup path. Record policy decisions and command observations from the first operation.

**Exit evidence** · A real local model can inspect, edit and request a test on the fixture. Denial, expiry, model failure, cancellation and resource limits each produce an accurate outcome. Repeated submission returns the same task.

## Phase 5 · Web application

Build a responsive authenticated interface for project selection, prompt entry, session history, live execution, approval and cancellation. Show the current stage, public rationale, inspected files, candidate changes, command status, outputs, warnings and validation. Use server events for live updates and authenticated replay. Render only validated public text segments from the response stream. Exclude private reasoning and raw tool frames.

| User action | Proposed API | Required scope |
| --- | --- | --- |
| Sign in or sign out | Passkey challenge, verification and session revocation routes | Exact origin and current challenge or session |
| Select a project and start | `GET /projects`, `POST /tasks` | Current membership, explicit project choice and task quota |
| Review history and follow a task | `GET /tasks`, `GET /tasks/{id}`, `GET /tasks/{id}/events` | Owner and live project membership, including replay |
| Decide an approval or cancel | `POST /tasks/{id}/approvals/{request}`, `POST /tasks/{id}/cancel` | Current rights, CSRF proof, action preconditions and stronger verification for approval |
| View the diff or report | `GET /tasks/{id}/diff`, `GET /tasks/{id}/report` | Owner, project rights and bounded format selection |

**Exit evidence** · A signed-in user can start, monitor, reconnect, inspect, approve or deny and cancel a real task on desktop and mobile. Browser authorization and server-side state agree after reconnection and session expiry.

## Phase 6 · Evidence and reporting

Seal the import manifest before edits. For the final candidate run Git's `diff --no-index` between two clean snapshot directories with external diff and text conversion disabled. Isolate Git configuration, ignore repository metadata and include new, removed, binary and previously untracked eligible files. Interpret exit 0 as equal and 1 as different. Treat other results as a failed comparison. Reconcile the diff with independent path, content, directory and mode manifests. Preserve the original working tree's pre-existing edits as part of the baseline.

Generate both Markdown and JSON from the same versioned record, including partial and failed runs.

| Record section | Evidence |
| --- | --- |
| Identity | Task ID, authorized prompt, project label, model profile, start and finish UTC times, duration and final status |
| Analysis | Inspected structure, identified technologies, read paths, findings and limits on coverage |
| Changes | Created, updated and removed paths, rationale, before and after digests, Git diff, candidate and applied revisions |
| Commands | Profile, displayed argument vector, relative working directory, revision, start, duration, exit or termination reason, bounded output and truncation |
| Validation | Tests, builds and lint checks, expected checks, observed counts where available, missing checks, failures and outstanding issues |
| Security | Tool requests and decisions, approvals, policy version, sandbox lifecycle, resource events, cancellation and cleanup evidence |
| Outcome | Evidence-backed accomplishments, uncompleted items, limitations, recovery state and next steps |

Define success criteria before dispatch. Analysis requires recorded observations. An edit requires the intended delta and successful required checks on that exact revision. A newer edit invalidates earlier validation. A request to update the real checkout requires a verified publication receipt. Show staged, applied, conflicted and unverified states explicitly. Missing evidence, unexpected changes, failed required checks or uncertain cleanup block a success claim.

**Exit evidence** · Independently compare the fixture's before and after trees, runner receipts and both exports. Verify redaction and report consistency for successful, rejected, cancelled, conflicted, failed and interrupted runs.

## Phase 7 · Security acceptance

Use the [threat model](../THREAT_MODEL.md) as the control review matrix. Require documented evidence for each trust boundary and record any unresolved risks.

- Check project-root confinement, file types, link policy, mount identities and separation of candidate and live data.
- Confirm workload identity, capabilities, namespaces, syscall policy, device and socket inventory, resource ceilings and network isolation from effective runtime state.
- Trace decisions for untrusted prompt, repository and tool data to the same independent policy, approval and project checks.
- Review authorization coverage for sessions, task ownership, SSE delivery and replay, cross-project isolation, reports and publication.
- Reconcile quota events, termination, audit continuity, storage recovery and restart behavior.

**Exit evidence** · Each control has an owner, recorded observation and disposition. Escalate gaps for review. Keep public access disabled while any required boundary remains unverified.

## Phase 8 · End-to-end verification

Use a small repository with a known failing test and a pre-existing user edit. Record the baseline, submit the fix through the browser, observe local inference, capture the initial failing check, stage the fix, rerun the check and review the diff. Verify the user edit survives. Exercise the approved write-back path on an exclusively managed fixture and confirm the final bytes and both reports.

Run a separate cancellation case and confirm termination at the engine. Verify recovery across service restart, stale delivery and duplicate submissions. Reconcile task history, cleanup and retained data. After explicit deployment approval, verify the external HTTPS workflow, certificate renewal, restricted listener set and authenticated task stream from an authorized external client.

**Release record** · Include exact versions, model and image digests, measured resources, effective policy, listener inventory, test results, task reports, remaining limitations and operator approval. If commissioning fails, disable ingress and new work, stop active jobs, reconcile writes and retain the audit and recovery records.

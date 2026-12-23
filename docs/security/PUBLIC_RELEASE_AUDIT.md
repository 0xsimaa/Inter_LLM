# Public GitHub release security audit

**Decision · PUBLIC RELEASE BLOCKED**

Review date 23 December 2026. Scope includes the visible working tree, index and all local Git objects at the review baseline. The new files and edits are uncommitted. This report covers disclosure and release readiness. Runtime isolation remains a separate commissioning decision.

## Executive summary

A public release of the existing Git history would disclose an author and committer identity plus the original machine inventory. Current documentation now describes a reference system and operational requirements. Those edits cannot remove material from an earlier commit. The owner must decide which identity and history may be published. There is also no project license or independently verified GitHub access policy.

The local rules identified no live credential in working files or historical file contents. The two email indicators refer to one identity in commit metadata. No credential value, address or raw host inventory is reproduced here. No repository was published, pushed, made public or rewritten.

## Critical findings

No confirmed secret, private key, privileged deployment, or active public execution endpoint was identified in the inspected repository. The checks are limited to visible local material and heuristic patterns.

## High-risk findings

| ID | Evidence | Status and remediation |
| --- | --- | --- |
| H1 · Historical disclosure | Commit `67ad1fc`, raw commit lines 2–3 contain author and committer names and an unmasked email. The same revision contains a detailed host profile at `docs/HARDWARE.md` lines 3–43 and `docs/PHASE_2_PREFLIGHT.md` lines 3–36 and 62–70. | Open release blocker. Confirm consent for all identifying metadata. Obtain explicit authority for a separately reviewed sanitized publication history or a clean release snapshot. Retain the original privately. A new redaction commit alone preserves the prior bytes. |
| H2 · Unconfirmed public contribution boundary | No checked-in workflow uses privileged execution. The remote's runner assignments, organization policies, webhooks, app grants and Actions secrets were outside the local checkout. | Verify these settings before switching visibility. Keep the operator machine and both Docker daemons outside all pull-request execution. Disable Actions until an approved isolated configuration exists. The remote control status remains unverified. |

## Medium-risk findings

| ID | Location | Status and action |
| --- | --- | --- |
| M1 · Host-specific operational detail | Historical `README.md` lines 12 and 25, `THREAT_MODEL.md` lines 17 and 19, the two H1 diagnostic files, and the draft Phase 2B inventory and tests | Working copies sanitized. Removed the operator name, actual mappings, device and kernel identifiers, inventories, host time zone, raw preflight output and observed port list. Keep future raw evidence private. |
| M2 · Supply chain | [Source verification](../phase-2b/SUPPLY_CHAIN_VERIFICATION.md) and [dependency matrix](../phase-2b/DEPENDENCY_MATRIX.md) | The community launcher lacks authenticated local artifact evidence. gVisor remains unqualified. No executable release, automatic installation or job admission should accompany these examples. |
| M3 · License and distribution | Repository root, all original sources and documents | No project license found. Obtain owner selection and a rights review for code, documentation, contributions and redistributable assets before offering an open-source release. No third-party code or model weights were vendored. |
| M4 · Local material entering a release | Root ignore files were absent at baseline | Added Git exclusions and a deny-all Docker build context. Explicit staging, previously tracked data and release archives still require inspection. Do not package the entire working directory. |

## Low-risk findings

- **L1** · The original README described only early design work. It now explains the implemented checks, local demonstration, inactive examples, planned components and limits. [README](../../README.md)
- **L2** · No issue forms, contribution guide, dependency updater or private reporting channel was confirmed. The security contract asks contributors to omit sensitive evidence. Provide a verified private reporting route and reviewed contribution templates before inviting reports. [Reporting policy](../../SECURITY.md#responsible-reporting-and-contributions)
- **L3** · The review uses custom offline checks. Add an independently maintained scanner and a reviewed advisory data source before release. Check archives, release assets, Git LFS objects, issue attachments and remote-only refs separately if present.

## Files requiring modification and changes made

| Files | Review result |
| --- | --- |
| [README](../../README.md), [hardware profile](../HARDWARE.md), [preflight](../PHASE_2_PREFLIGHT.md), [threat model](../../THREAT_MODEL.md) | Replaced machine-specific findings with retained technical decisions and example budgets. |
| [Security contract](../../SECURITY.md), [repository audit](../phase-2b/REPOSITORY_AUDIT.md), [worker identity](../phase-2b/WORKER_IDENTITY_DESIGN.md), [rootless design](../phase-2b/ROOTLESS_DOCKER_DESIGN.md) | Added private reporting guidance and minimized identifying inventory. |
| [Ignore rules](../../.gitignore) and [Docker build context](../../.dockerignore) | Exclude local runtime data, credentials, operator state, model artifacts, logs and caches. Keep templates reviewable. |
| [Host inventory](../../scripts/phase-2b/inspect_host.py), [control tests](../../tests/phase-2b/test_controls.py) | Default mapping output is aggregated. Test fixtures use invented principals and shifted allocation values. Treat local inventory output as private. |
| [Release scanner](../../scripts/security/audit_release.py) and [tree checks](../../scripts/phase-2b/check_tree.py) | Added value-suppressing review of local history, metadata, files, public links, formatting and Python syntax. |

Retain proposed private IPC names, synthetic test cases, reference budgets, package versions, public distribution packager names and public signing fingerprints for reproducibility. They identify design choices and external package provenance. Actual usernames, credential values, raw host paths, current listener ownership, assigned subordinate IDs, internal topology and local service logs are unnecessary for publication.

## Git history and credential checks

The checkout contained its full local history. Both local branch references resolved to one initial commit. `git rev-list --all --reflog --count` returned 1. `git log --all --reflog --format='%h' --name-status` showed seven additions and zero deletions. `git fsck --full --no-dangling --no-progress` completed successfully. The object scan read seven blobs and one commit, enumerated three trees and found zero annotated tags. The index contained seven tracked regular files. No earlier deleted file was present locally.

`python -I -B scripts/security/audit_release.py` reviewed 36 visible working files including untracked files and checked for ignored files, historical blobs and commit metadata without printing matched text. It returned 1 for the two H1 metadata indicators. The scanner reports private key and certificate headers, provider and cloud tokens, URI credentials, bearer and session patterns, assignments, private addresses, email addresses, personal paths and sensitive filenames. Opaque, special or oversized files require manual review. Scanner tests use synthetic values. A separate local configuration check found no embedded URL userinfo, extra HTTP header or credential-like setting name in the inspected Git configuration.

A manual review of all current file categories and baseline content supplemented pattern checks. No committed environment file, key, certificate, password, token, cloud credential, database URI, personal checkout path or private address requiring credential rotation was identified. If a credential is later confirmed, revoke and rotate it at its issuer, assess access records and separately review removal from every distribution channel. Never paste the value into an issue or report.

Local review cannot cover other clones, server-side objects, masked filesystem contents, previous releases or copies outside Git. Regex coverage is finite and can miss opaque or fragmented material. The repository contains no standalone secret-scanning service. Dedicated scanners and live advisory access were unavailable.

## Executable and configuration review

| Area | Findings |
| --- | --- |
| Docker and mounts | Six inactive examples. The service starts with a failing condition. The policy forbids privileged jobs, devices, host mounts, published ports, shared host namespaces and fallback. Only the hypothetical runner owns a private endpoint. System socket examples in the future operator plan are restricted to inspection. Unsafe strings in mutation tests are rejected inputs. |
| Shell and network | Python utilities use fixed argument vectors for local Git and signature verification. No model-generated shell execution or application listener exists. Operator commands are fenced documentation. Job networking is set to none. Native systemd verification remains blocked in this session. |
| Identity and authorization | Authentication, approval, authorization and containment are documented future controls. No live API, login, web app or job harness implements them. Opening a hosted service would require an independent review. |
| Repository contents | Markdown, Python review scripts and tests, inert JSON, environment and unit examples and two ignore files. No active shell scripts, Go or TypeScript implementation, Dockerfiles, Compose manifests, Actions workflows, embedded logs, build outputs or runtime secrets were found. |

## Dependency and licensing review

The normal demonstration uses the Python standard library. The optional offline archive audit uses installed pyalpm and GnuPG. No application dependency manifests, dependency lockfiles, workflow dependencies or vendored dependency tree were present. The [matrix](../phase-2b/DEPENDENCY_MATRIX.md) records distribution licenses, upstream projects, optional components and unresolved release identities. Offline package integrity checks matched eleven cached archives with six incomplete. These results give no assurance about current advisories. Online release and advisory data were inaccessible. No version-specific advisory is claimed. Future dependencies require reviewed locks, a software inventory, license notices, authenticated provenance and advisory review.

## GitHub controls and remediation order

1. **Hold publication.** Choose an owner-approved treatment for H1, including identity metadata, historical trees, tags and release assets. Review a candidate from a fresh clone before any publication decision. Rewriting, deletion, pushing and visibility changes require explicit approval.
2. **Confirm repository settings.** Review organization, collaborator, deploy-key and app access privately. Verify that neither repository nor organization runners can dispatch untrusted jobs to a host with infrastructure authority. Keep Actions disabled until reviewed. Keep secrets and deployment environments unavailable to pull-request code.
3. **Protect the default branch.** Require independent reviews and status checks, dismiss stale approvals, restrict direct pushes, bypasses, force pushes and deletion. Assign trusted owners for security controls, workflows and deployment plans once maintainers are identified.
4. **Define future CI permissions.** Use ephemeral hosted execution, explicit read-only repository access, no inherited secrets, write token or identity-token grant, no privileged mounts, no cross-trust cache promotion and no automatic execution of untrusted contributions in a privileged event. Pin external actions to reviewed immutable revisions. Restrict releases to separately approved trusted revisions.
5. **Complete project metadata.** Select licensing and private reporting channels. Add a dependency update policy when actual manifests exist. Review issue templates for accidental requests for secrets or raw logs. Enable appropriate secret scanning and push protection if available.
6. **Revalidate the exact candidate.** Review all refs, index, attributes, symlinks, ignored files and final release archive. Re-run local checks, independent secret scanning and current advisory checks. Record reviewer disposition of every finding.

Current GitHub settings and product features were not verified online. These are proposed control requirements. Reference targets include [Actions secure use](https://docs.github.com/en/actions/reference/security/secure-use), [secret scanning](https://docs.github.com/en/code-security/secret-scanning/introduction/about-secret-scanning) and [branch protection](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-protected-branches/about-protected-branches).

## Validation and remaining risks

The [Phase 2B completion report](../phase-2b/PHASE_2B_COMPLETION_REPORT.md) records exact commands and outcomes. No public repository setting was read or changed. Local fixes reduce new disclosure risk. Historical contact and machine data remain in the original commit. Missing license approval, unverified GitHub trust boundaries and incomplete independent scans keep publication on hold.

**PUBLIC RELEASE BLOCKED**

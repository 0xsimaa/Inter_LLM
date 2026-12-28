# Threat model (local beta)

Scope: one person running InterLLM on their own Linux computer, loopback only. Out of scope: internet exposure, several users, hostile local accounts.

| Threat | Mitigation | Residual risk |
|---|---|---|
| A prompt-injected or confused model damages the project | The model works only in a disposable workspace through a closed tool set; the original is writable only by the restricted publisher after a signature you create | A plausible but harmful diff that a reviewer approves |
| The web application is compromised or lies about a change | Publication needs an Ed25519 signature made with a key the application cannot read, bound to the exact proposal digest, project, task and snapshot; single use; at most 30 minutes; the publisher re-verifies the original and every old file hash | A compromised application can still refuse service or show you a misleading page: always compare the terminal diff with the browser diff |
| A web page tries to reach the local service (DNS rebinding, CSRF, cross-origin reads) | Host allow-list (421), CSRF token, `Origin` check, `SameSite=Strict` cookie, restrictive CSP, no CORS | A local process under your account is not stopped by any of this |
| A project file contains instructions aimed at the model | Project text is fenced as untrusted data; the model can only call validated tools; nothing the model says is executed | The model may still be misled into a wrong edit, which is why review is mandatory |
| Secrets in the project leak to the model, the database or a report | Protected-file and content filters at import, search, preview, prompt and report time; the model cannot read your home or key files | Filters cannot recognise every secret |
| Path tricks (traversal, symlinks, hard links, TOCTOU) on the original | Canonical paths, directory-descriptor traversal with `O_NOFOLLOW`, regular single-link files only, hash re-check immediately before each write, post-write verification and rollback | Root-level adversary |
| A crash during publication | Journal, backups and recovery at start-up | Disk-level corruption |
| The model process misbehaves | bubblewrap sandbox without network or home; memory admission; timeouts; health checks; the task fails with a plain message and nothing is changed | A kernel-level sandbox escape |
| Resource exhaustion | Admission control against available memory with a desktop reserve; one inference task at a time; bounded sizes and token budgets | Very low memory machines may be unable to run a task |
| Malicious dependency or model download | Hash-locked wheels, locked npm packages without install scripts, pinned model revision and SHA-256, pinned llama.cpp commit | Compromise of the upstream project before it was pinned |
| Code from a repository is executed on the host | Not possible in this release: there is no execution path; execution tools return `BLOCKED` | None by design |

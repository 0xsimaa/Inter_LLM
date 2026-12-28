# Security policy

InterLLM is a **local, single-user tool**. It binds to `127.0.0.1`, runs as your own operating-system account and is not designed to be exposed to a network. This page describes what it protects against, what it does not, and how to report a vulnerability.

## Reporting a vulnerability

Please do **not** open a public issue for a security problem.

Use GitHub's **private vulnerability reporting** for this repository (Security tab, "Report a vulnerability"). If that option is not shown, the maintainers have not enabled it yet: open a public issue titled "security contact request" that contains **no technical details**, and a maintainer will arrange a private channel.

Include the version (`./interllm version`), what you did, what you expected and what happened. Never include passwords, approval keys, tokens, private repository contents or unredacted logs.

This is a volunteer-maintained beta; there is no guaranteed response time and no bug bounty.

## Supported versions

Only the latest `0.7.x` beta receives security fixes.

## What is protected

| Control | Behaviour |
|---|---|
| Localhost only | The API binds to `127.0.0.1`. Requests whose `Host` header is not a loopback name are refused (HTTP 421), which blocks DNS-rebinding attacks. While the model is sandboxed (the default) it has no TCP listener at all. |
| Accounts | Every user creates their own account during `./interllm init`. There are no default credentials, and weak or common passwords are always refused. Passwords are stored as salted scrypt hashes. Sessions expire (default 8 hours), are stored hashed, and are revoked on logout and password reset. Login attempts are throttled. |
| Browser safety | Session cookie is `HttpOnly` and `SameSite=Strict`; every state-changing request needs a CSRF token and a matching `Origin`; cross-origin requests are refused; every response carries a restrictive Content-Security-Policy; project text is rendered as text, never as HTML; exports are escaped. |
| Project isolation | Each project is a sanitized copy in InterLLM's own data directory. Paths are canonicalised and traversed without following links; one project cannot read another project's files. |
| Protected files | Private keys, `.env` files, credential stores, cloud and SSH configuration and similar files are never imported, indexed, shown, sent to the model or included in reports. |
| The model | Runs in a bubblewrap sandbox with no network, an empty home directory, read-only weights and a private Unix socket. It never receives signing keys. If the sandbox cannot be created, the model is **not started**: there is no unsandboxed fallback unless you explicitly set `INTERLLM_MODEL_SANDBOX=off`. |
| Edits | The model can only propose changes inside a disposable workspace through a closed set of validated tools. It cannot run commands. |
| Human approval | Changes reach your original project only after you sign the exact diff with a passphrase-protected Ed25519 key that the application cannot read. Signatures are bound to the proposal digest, project, task and snapshot; they are single-use and expire within 30 minutes. The restricted publisher re-checks everything, including every old file hash, before it writes. |
| Project execution | Disabled in this release. No project code is run on your computer, and static syntax checks are never reported as test results. |
| Supply chain | Python dependencies are installed from a hash-locked file (`--require-hashes`, wheels only); frontend packages from `package-lock.json` with install scripts disabled; the model download is pinned to a Hugging Face commit and verified against a pinned SHA-256 before use; the inference engine is built from a pinned llama.cpp commit. |
| Telemetry | None. The application sends no analytics and makes no update or AI-provider requests. Network access happens only when you run the installer (package registries, the model host, the llama.cpp source) or `./interllm models install`. |

## What is **not** protected

- **Same-account attackers.** Everything runs as your user. Malware or another process under your account can read your data and the running services, and can capture a passphrase you type. Filtering and signing reduce mistakes; they are not a defence against a compromised account.
- **A reviewer who approves a harmful change.** A small model can produce wrong or harmful code that looks plausible. Reading the diff is the control. Run your own tests afterwards.
- **Sensitive repositories.** Filtering is based on file names and content patterns and cannot recognise every secret. Do not register directories that contain secrets you cannot afford to expose to a local model and to the application's database.
- **Remote or multi-user use.** Not supported and not hardened. A TOTP-based "remote profile" exists in the code, is disabled and is outside this release's supported scope.
- **Absolute guarantees.** No claim of complete security is made. See the [threat model](docs/THREAT_MODEL.md) and the [scan results](docs/security/SCAN_RESULTS.md).

## Safe use

1. Work on a Git branch or a disposable copy first.
2. Read every diff. Treat deletions and changes to configuration, dependency and build files with extra care.
3. Keep the approval key private and use a passphrase different from your login password.
4. Do not register your whole home directory, system directories or directories with credentials.
5. Do not publish logs, reports or database files without checking them first.

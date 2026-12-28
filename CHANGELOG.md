# Changelog

This project follows [Semantic Versioning](https://semver.org/) loosely while it is in beta: minor versions may change behaviour, and every change that affects security or your data is listed here.

## 0.7.0-beta - first public beta

First public release: local, single-user, Linux, localhost only.

### Added
- Local project import with a sanitized, indexed copy; file explorer; full-text, symbol and file-name search (SQLite FTS5).
- Natural-language tasks executed by a local model (llama.cpp, Qwen2.5-Coder-1.5B Q4_K_M by default) inside a bubblewrap sandbox with no network and a private socket.
- Platform-driven per-file planning, deterministic code placement and indentation, and post-edit verification of what the request named.
- Git-style diff review with live task timeline; reject at any time.
- Independent human approval: Ed25519 signature over the exact diff, made in your own terminal with a passphrase-protected key the web application cannot read; single-use, expiring, snapshot-bound; partial approval.
- A restricted publisher as the only writer to your original project; signed undo of published changes.
- Reports with Markdown, JSON and HTML export (PDF through the browser's print dialog).
- Model management with hardware detection, memory-aware admission and a pinned, hash-verified model download.
- A thin `./interllm` command (`init`, `start`, `stop`, `restart`, `status`, `health`, `logs`, `doctor`, `add-project`, `pick-project`, `refresh-project`, `approve`, `models`, `backup`, `restore`, `update`, `repair`, `uninstall`).
- An installer that runs as your own user, never uses `sudo`, checks prerequisites and prints the exact commands for your distribution.
- Security hardening: host-header allow-list, CSRF tokens, same-origin checks, strict CSP, HttpOnly SameSite=Strict cookies, rate limiting, request-size limits, protected-file filtering, salted scrypt password storage, audit log.
- Release tooling: reproducible tar.gz and zip archives with checksums, SBOM, secret scanner, documentation link checker.

### Changed
- The interface explains capabilities in plain language: "Project execution is disabled in this release." Tests and builds are reported as *not run*, never as passed.
- Weak passwords are always refused. There are no default accounts or demo credentials.

### Not included in this release
- Running project tests or builds (project execution is disabled; the experimental code path is not supported).
- Remote access, TLS, multi-user hosting, cloud inference. An experimental TOTP profile exists in the code, is disabled and is **not supported**.

### Known limitations
See the *Current limitations* section of the [README](README.md) and [docs/benchmarks/MODEL_RELIABILITY_2026-12-28.md](docs/benchmarks/MODEL_RELIABILITY_2026-12-28.md).

## Earlier development (not released)
Versions 0.1 to 0.6 and 0.7.0-rc1 were private development builds and were never published. Their history is intentionally not part of this repository.

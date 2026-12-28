# Architecture

InterLLM is a small set of cooperating processes that all run as **your** user on **your** computer. Nothing listens on a public interface.

```mermaid
flowchart LR
  subgraph You["Your computer, your account"]
    B["Browser<br/>http://127.0.0.1:8100"]
    A["Web application<br/>FastAPI + React UI"]
    DB[("SQLite<br/>accounts, tasks, audit")]
    IDX[("Sanitized project copy<br/>+ FTS5 search index")]
    WS[("Disposable workspace<br/>per task")]
    subgraph SB["bubblewrap sandbox: no network, no home, read-only weights"]
      M["llama.cpp server<br/>local GGUF model"]
    end
    AP["Approval tool<br/>(your terminal, your passphrase)"]
    K[("Ed25519 approval key<br/>never read by the app")]
    PUB["Restricted publisher<br/>separate process"]
    O[("Original project<br/>directory")]
  end
  B -- "REST + SSE<br/>session cookie + CSRF" --> A
  A --- DB
  A -- "read" --> IDX
  A -- "edits only here" --> WS
  A -- "private Unix socket" --> M
  A -- "signed proposal" --> PUB
  AP -- "signs the exact diff" --> K
  AP -- "approval file you upload" --> B
  PUB -- "only writer of originals<br/>verifies signature, snapshot, hashes" --> O
  O -. "import (sanitized, filtered)" .-> IDX
```

## Trust boundaries

| Boundary | What crosses it | What is enforced |
|---|---|---|
| Browser to web application | HTTP on `127.0.0.1` only | Host-header allow-list (anything else gets 421), session cookie (`HttpOnly`, `SameSite=Strict`), CSRF token, `Origin` check, login throttling, bounded request bodies, restrictive CSP on every response |
| Web application to model | Prompts and replies over a private Unix socket | The model has no network, no home directory, no signing keys and read-only weights; its output is treated as untrusted text and every action it proposes is validated by the tool gateway |
| Model to files | Nothing directly | The model can only call a closed set of tools; every path is canonicalised and checked against the task's disposable workspace; protected files (keys, `.env`, credentials) are never copied into it |
| Web application to original project | **Nothing** | The application has no write path to your original directory |
| Publisher to original project | A change set, after verification | The publisher is the only code that writes originals. It requires an Ed25519 signature from a key the application never sees, bound to the proposal digest, the project, the task and the snapshot fingerprint; it is single-use, expires after at most 30 minutes, and every old file hash is re-checked immediately before writing |

## One task, end to end

1. **Import.** `add-project` copies the filtered, sanitized tree of your directory into InterLLM's own data directory and records its fingerprint. Symlinks, oversized files, binaries and protected files are left out.
2. **Plan.** For plain editing requests the platform splits the request per file, selects the relevant files, and later computes placement and indentation itself, so a small model only has to produce the new code.
3. **Edit.** The model works inside a disposable workspace through bounded tools (`read_file`, `insert_lines`, `replace_lines`, `modify_file`, `create_file`, `rename_file`, `find_symbol`, ...). Every step is checked: does the file parse, did existing definitions survive, was anything duplicated, is the requested thing actually there?
4. **Review.** The change set is a real unified diff against the sealed snapshot, shown in the browser. Syntax checks are reported as syntax checks, never as tests.
5. **Approve.** You download the proposal, review it again in your terminal with `./interllm approve sign`, and sign it with your passphrase-protected key. You upload only the resulting signature file.
6. **Apply.** The publisher verifies the signature and that the original still matches the snapshot, then writes exactly the approved files. A pre-change copy is kept so you can request a signed undo.
7. **Report.** A report records the request, the tool calls, the files changed, the checks that ran and what did **not** run.

## Project execution is disabled

This release never runs project code (tests, builds, scripts) on your computer. The repository still contains an experimental runner (`backend/runner`) that was designed for a separately provisioned container sandbox. It is **not installed, not started and not supported**. Without it the execution tools return `BLOCKED`, and there is no fallback that would run anything on the host. Syntax validation is the only automated check, and it is never reported as a test result.

## Components in the repository

| Path | Role |
|---|---|
| `backend/app/` | FastAPI application: authentication, projects, tasks, orchestrator, planner, tool gateway, reports, search, model management |
| `backend/publisher/` | Restricted publisher and the human approval tool |
| `backend/runner/` | Experimental, disabled execution runner (not part of the supported release) |
| `frontend/src/` | React and TypeScript user interface |
| `scripts/install/` | User-level installer |
| `scripts/local/` | `./interllm` command implementations and service management |
| `scripts/model/`, `scripts/model_sandbox.py` | Pinned model catalogue, downloader, llama.cpp build, bubblewrap launcher |
| `scripts/bench/`, `eval/` | Model evaluation tools and frozen task sets |
| `scripts/release/` | Release tooling: secret scan, SBOM, documentation check, archive builder |

Further reading: [security policy](SECURITY.md), [threat model](docs/THREAT_MODEL.md), [configuration](CONFIGURATION.md), [API reference](docs/API_REFERENCE.md).

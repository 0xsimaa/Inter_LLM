# InterLLM

**A local-first AI coding assistant for repository analysis, intelligent file editing and human-reviewed code changes.**

![Version](https://img.shields.io/badge/version-0.7.0--beta-blue) ![Platform](https://img.shields.io/badge/platform-Linux-lightgrey) ![Python](https://img.shields.io/badge/python-3.12%2B-blue) ![Mode](https://img.shields.io/badge/mode-localhost%20only-green)

## Overview

InterLLM lets you point a language model at a project on your own computer, ask for a change in plain English, review the result as a Git-style diff, and apply it only after you sign the exact diff with your own key.

It is for developers and students who want an AI coding helper that **keeps their code on their machine**: the model runs locally with [llama.cpp](https://github.com/ggml-org/llama.cpp) on your CPU, RAM and disk, in a sandbox without network access. There is no cloud AI provider, no account with anyone, and no telemetry. Every installation is independent.

> **Beta software.** The default model is small and makes mistakes. InterLLM never changes your project without your signature, and in this release it **never runs your project's code** (no tests, builds or scripts). Always read the diff and run your own tests.

## Key features

- Select a local directory or repository; browse a filtered, sanitized view of it; search file names, symbols and content (SQLite FTS5).
- Describe a change in natural language; the platform plans per-file edits, places code itself, and verifies that the requested change is present and nothing else was damaged.
- Review changes as a Git-style diff with a live task timeline.
- **Independent human approval:** sign the exact diff with a passphrase-protected Ed25519 key that the web application cannot read; approve all files or only some; reject at any time.
- A restricted publisher is the only component that can write to your original project, and it re-verifies everything first.
- **Signed undo** of previously approved changes.
- Detailed reports, exported as Markdown, JSON or HTML (PDF through your browser's print dialog).
- Model management, hardware detection and memory-aware admission; backup and restore; stop, restart, update and uninstall commands.
- Secrets in your project (keys, `.env` files, credential stores) are filtered out before anything reaches the model.

## Screenshots

Real screenshots of the production build with a synthetic sample project. The CPU model name on the *Model management* page was redacted before capture; the page shows low free memory because other programs were running, which is why job admission reads "delaying".

| | |
|---|---|
| ![Login](docs/assets/screenshots/01-login.png) **Login** | ![Dashboard](docs/assets/screenshots/02-dashboard.png) **Dashboard** |
| ![Projects](docs/assets/screenshots/03-projects.png) **Projects** | ![File explorer](docs/assets/screenshots/04-file-explorer.png) **File explorer and search** |
| ![New task](docs/assets/screenshots/05-new-task.png) **New task** | ![Live task](docs/assets/screenshots/06-live-task.png) **Live task monitoring** |
| ![Diff review](docs/assets/screenshots/07-diff-review.png) **Diff review** | ![Approval](docs/assets/screenshots/08-approval.png) **Signed approval** |
| ![Report](docs/assets/screenshots/09-report.png) **Detailed report** | ![Models](docs/assets/screenshots/10-models.png) **Model management** |
| ![Settings](docs/assets/screenshots/11-settings.png) **Settings** | <img src="docs/assets/screenshots/12-mobile.png" alt="Mobile layout" width="220"> **Mobile layout** |

## How it works

```mermaid
flowchart LR
  A[Select project] --> B[Analyze repository]
  B --> C[Submit prompt]
  C --> D[Generate changes]
  D --> E[Review diff]
  E --> F[Sign approval]
  F --> G[Apply changes]
  G --> H[Generate report]
  E -. reject .-> H
```

1. **Select project.** InterLLM imports a sanitized copy and indexes it. Your original is only read. If you edit the project yourself later, run `./interllm refresh-project NAME` so the copy follows.
2. **Submit prompt.** Say what to change and what to keep.
3. **Generate changes.** The local model edits a disposable workspace through validated tools; the platform checks every step.
4. **Review diff.** You see the exact change set. Rejecting leaves the original byte-for-byte unchanged.
5. **Sign approval.** In your own terminal, you review the same diff again and sign it with your passphrase-protected key.
6. **Apply.** The restricted publisher verifies the signature, the snapshot and every old file hash, then writes exactly the approved files.
7. **Report.** A report records what was asked, what changed, which checks ran, and what did **not** run.

## Architecture

```mermaid
flowchart LR
  subgraph PC["Your computer (one user account, loopback only)"]
    BR["Browser<br/>127.0.0.1:8100"] --> APP["Web application<br/>FastAPI + React"]
    APP --- DB[("SQLite")]
    APP --> IDX[("Sanitized copy<br/>+ search index")]
    APP --> WS[("Disposable<br/>workspace")]
    APP == "private Unix socket" ==> MODEL
    subgraph SBX["bubblewrap sandbox: no network, no home, read-only weights"]
      MODEL["llama.cpp + local model"]
    end
    TOOL["Approval tool<br/>your terminal + your key"] -. "signature file you upload" .-> APP
    APP -- "signed proposal" --> PUB["Restricted publisher"]
    PUB -- "only writer" --> ORIG[("Original project")]
    ORIG -. "import" .-> IDX
  end
```

Trust boundaries: the **model** only proposes; the **web application** can never write your original project; the **approval key** never enters the application; the **publisher** is the single writer and re-verifies every approval. Details: [ARCHITECTURE.md](ARCHITECTURE.md), [SECURITY.md](SECURITY.md), [threat model](docs/THREAT_MODEL.md).

## Requirements

| | Minimum | Recommended |
|---|---|---|
| OS | Linux x86-64 (tested on Arch Linux; others unverified) | A current distribution |
| Python | 3.12 | 3.13 or newer |
| Node.js / npm | Node 20.19 | Node 22 LTS or newer |
| Build tools | Git, CMake, Make, a C++ compiler | |
| Sandbox | bubblewrap with unprivileged user namespaces | |
| RAM | about 3 GiB free for the default model | 8 GiB or more in total |
| Disk | about 5 GiB free | |
| CPU | 4 cores | 8 threads; a GPU is not used by the default build |
| Folder chooser (optional) | `zenity` or `kdialog` | |
| PDF export (optional) | any browser (Print → Save as PDF) | |

Details and per-distribution commands: [INSTALLATION.md](INSTALLATION.md).

## Installation

The installer runs as your own user, uses no `sudo` and installs no system packages. First install the prerequisites yourself (Arch Linux shown; other distributions in [INSTALLATION.md](INSTALLATION.md)):

```sh
sudo pacman -S --needed python nodejs npm git cmake base-devel bubblewrap zenity
```

Then:

```sh
git clone https://github.com/0xsimaa/Inter_LLM.git
cd Inter_LLM
./install.sh                # builds everything, downloads the pinned model (about 1.1 GiB) and verifies its SHA-256
./interllm init             # creates your account and your approval key
./interllm start
```

Open <http://127.0.0.1:8100/>. Stop with `./interllm stop`. If you downloaded an archive instead of cloning, extract it and run the same commands inside the extracted folder (use `bash install.sh` if the executable bit was lost).

## First launch

1. `./interllm init` asks for a **user name and password** for the web interface, and a **separate passphrase (at least 12 characters) for your approval key**. There are no default credentials. Weak passwords are refused.
2. Sign in at <http://127.0.0.1:8100/>.
3. **Projects → Choose folder** (or `./interllm add-project /path/to/project`) and confirm the import.
4. The default model, Qwen2.5-Coder-1.5B, is installed by `./install.sh`. See **Model Management** to look at alternatives.
5. **New Task:** choose the project and describe one small change. Review the diff, then reject it or sign it ([workflow below](#reviewing-and-approving-changes)).

## Example prompts

| Goal | Prompt |
|---|---|
| README | `In README.md add a "Usage" section that shows the existing command-line options. Keep all existing text.` |
| Bug fix | `In shop/cart.py the total() method ignores quantities. Fix it so price is multiplied by quantity. Do not change add().` |
| Explain | `Explain what backend/store.py does and how each function is used. Do not modify any files.` |
| Refactor | `In utils.py move the date parsing in load() into a new helper parse_date(text). Keep behaviour identical.` |
| Feature | `In shop/cart.py add a method remove(self, name) to Cart that deletes an item by name. Do not change add or total.` |
| Documentation | `Add docstrings to every public function in textkit/clean.py. Do not change the code.` |
| Tests | `In tests/test_cart.py add a test for Cart.remove, following the style of the existing tests.` |
| Several files | `Add a count() method to Cart in shop/cart.py and mention it in README.md.` |

Small models work best with one precise request that names the file.

## Reviewing and approving changes

```sh
# 1. In the browser: open Code Review, read the diff, choose "Download proposal".
# 2. In your own terminal: review the same diff again and sign it.
./interllm approve sign "$HOME/Downloads/proposal-1a2b3c4d.json" \
    --original "$HOME/code/my-app" \
    --out "$HOME/approval-1a2b3c4d.json"
# 3. In the browser: "Load signed approval file", then "Approve & apply".
```

Use the file names your browser produced and the directory you registered. The tool asks you to type a digest prefix and your key passphrase.

- **Reject** at any time: the original stays byte-for-byte unchanged.
- **Signature checks:** the signature covers the exact diff, project, task and snapshot. It is single-use and expires within 30 minutes. A stale proposal (the project changed since the snapshot) is refused.
- **Partial approval:** untick files in the review page; the smaller proposal has a new digest that you sign again.
- **Undo:** the report of an applied task offers **Undo published changes**, which is a new proposal you sign. It is refused if any affected file changed after publication.

More: [USER_GUIDE.md](USER_GUIDE.md).

## Model management

The default is `qwen2.5-coder-1.5b-q4km` (1.04 GiB, Apache-2.0). An optional 3B model exists in the catalogue (Qwen Research License; requires accepting its terms; not evaluated by this project).

```sh
./interllm models list
./interllm models install qwen2.5-coder-3b-q4km --accept-license
./interllm models select qwen2.5-coder-3b-q4km && ./interllm restart
```

Downloads are pinned to a fixed revision and verified against a SHA-256 before use. See [MODEL_GUIDE.md](MODEL_GUIDE.md).

## CLI reference

| Command | Purpose |
|---|---|
| `./install.sh [--dry-run] [--no-model] [--no-llama] [--skip-frontend] [--yes]` | Install or upgrade for your user; `--dry-run` only reports |
| `./interllm init` | Create the first account and your approval key |
| `./interllm start` / `stop` / `restart` | Start or stop the services (stop also ends the sandboxed model) |
| `./interllm status` / `health` / `logs [api\|model\|publisher]` | Inspect the running services |
| `./interllm doctor` | Check prerequisites and measured resources |
| `./interllm add-project DIR [--name NAME]` / `pick-project` | Register a project (typed path or folder dialog) |
| `./interllm refresh-project NAME` | Re-import a project after you edited it outside InterLLM (editor, `git pull`) |
| `./interllm list-projects` / `remove-project NAME [--with-history]` | List or unregister projects (originals are never touched) |
| `./interllm approve sign\|review ...` | Review and sign proposals with your approval key |
| `./interllm models list\|install\|select\|remove` | Manage models |
| `./interllm create-user NAME [--admin]` / `list-users` / `reset-password NAME` | Manage accounts |
| `./interllm backup [--out DIR]` / `restore FILE` | Back up or restore the database |
| `./interllm sandbox-status` | Is the model sandbox available; execution is disabled in this release |
| `./interllm version` / `update` / `repair` / `uninstall [--purge]` | Maintenance |

## Project structure

```text
install.sh, interllm       installer and command-line tool
backend/app/               web application (API, planner, tools, reports, search)
backend/publisher/         restricted publisher and the approval tool
backend/tests/             test suite
frontend/                  React + TypeScript interface
scripts/                   installer, model tooling, release and evaluation tools
eval/                      frozen model-evaluation task sets
docs/                      additional documentation and screenshots
```

## Privacy and security

- The model runs locally inside a bubblewrap sandbox: no network, no home directory, read-only weights, reachable only through a private socket.
- Your code, prompts and reports stay on your computer. No cloud AI account is needed, and there is no telemetry.
- The web interface listens only on `127.0.0.1`.
- Keys, `.env` files and credential stores are filtered out before anything reaches the model, the database or a report.
- Changes reach your project only through the restricted publisher after you sign them.
- **Limits:** everything runs under your user account, so malware in that account is out of scope; filtering is pattern-based and cannot catch every secret; a harmful change that looks plausible can still be approved by a careless reviewer. **Review AI-generated changes carefully.**

See [SECURITY.md](SECURITY.md) (including how to report a vulnerability) and [PRIVACY.md](PRIVACY.md).

## Current limitations

- Small models can produce incorrect or incomplete edits. On this project's own fresh-task evaluation the default model got about 84 % of 44 editing tasks right ([details](docs/benchmarks/MODEL_RELIABILITY_2026-12-28.md)); the other tasks failed or needed rework. No accuracy is guaranteed.
- **Project execution is disabled:** tests, builds and scripts are never run on your computer. Syntax checks are shown but are never test results.
- Only configurations that were tested are supported: Linux x86-64, verified on Arch Linux. Other distributions may need changes.
- Remote access, hosting and multi-user use are outside this release.
- Human review is required for every change. Sensitive repositories need extra care.

## Troubleshooting

Common problems and fixes are in [TROUBLESHOOTING.md](TROUBLESHOOTING.md): missing prerequisites, the sandbox not starting, memory refusals, folder dialogs, expired or stale approvals.

## Updating

```sh
git pull --ff-only
./install.sh --yes
./interllm restart
```

Upgrades keep your accounts, approval key, projects, history and models. Run `./interllm backup` first if the data matters.

## Uninstallation

```sh
./interllm uninstall            # removes the program; keeps accounts, key, projects and models
./interllm uninstall --purge    # also deletes your data after a confirmation phrase
```

Your own project directories are never touched.

## Roadmap

These are **not** implemented in this release:

- Sandboxed execution of project tests and builds in a qualified container sandbox
- Automated testing and autonomous debugging on top of that
- Additional and larger coding models
- Broader operating-system and distribution support
- Secure remote access

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md). Please read [SECURITY.md](SECURITY.md) before reporting a vulnerability.

## License

InterLLM is released under the MIT License, Copyright (c) 2026 Mahaavia Imran ([LICENSE](LICENSE)). Third-party software and models keep their own licences: see [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

## Acknowledgements

Built on [llama.cpp](https://github.com/ggml-org/llama.cpp), the [Qwen2.5-Coder](https://huggingface.co/Qwen) models, [FastAPI](https://fastapi.tiangolo.com/), [React](https://react.dev/) and [Vite](https://vite.dev/). Full attribution: [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

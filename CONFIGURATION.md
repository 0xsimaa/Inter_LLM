# Configuration

Most installations need **no configuration**. `./install.sh` and `./interllm` set everything the services need. Settings are read from environment variables when the services start; neither the web application nor the model can change them.

## Where files live

By default InterLLM follows the XDG directories. Set `INTERLLM_HOME` to keep everything under one directory instead.

| What | Default | With `INTERLLM_HOME=/some/dir` |
|---|---|---|
| Config: `config.json`, approval key, approver public keys, channel key | `~/.config/interllm` | `/some/dir/config` |
| Data: database, imported projects, snapshots, workspaces, models, virtualenv, installed runtime | `~/.local/share/interllm` | `/some/dir/data` |
| State: logs, install record | `~/.local/state/interllm` | `/some/dir/state` |
| Cache | `~/.cache/interllm` | `/some/dir/cache` |

All of them are created with mode `0700`.

## Variables you may want

| Variable | Default | Meaning |
|---|---|---|
| `INTERLLM_HOME` | unset | Put config, data, state and cache under one directory |
| `INTERLLM_PORT` | `8100` | Port of the web application (always bound to `127.0.0.1`) |
| `INTERLLM_MODEL_SANDBOX` | `auto` | `auto` / `require`: the model starts only inside the bubblewrap sandbox. `off`: explicit opt-out that lets the model listen on loopback TCP without a sandbox. **Not recommended.** |
| `INTERLLM_PLANNER` | `1` | `0` disables the per-file planner and uses the general tool loop for every request |
| `AGENT_SESSION_TTL_S` | `28800` | Login session lifetime in seconds |
| `AGENT_EXTRA_PROTECTED` | unset | Extra glob patterns of files that must never be imported or shown. It can only add rules |
| `AGENT_ALLOWED_HOSTS` | `127.0.0.1,localhost,[::1]` | Accepted `Host` header names; any other gets HTTP 421 |
| `AGENT_USERNAME`, `AGENT_PASSWORD` | unset | Non-interactive account creation for automation only. Never put them in a file or on a command line |

A template with these names is in `.env.example`. Never commit a real `.env` file; `.gitignore` excludes it.

## Limits

Defined in `backend/app/config.py` (`Limits`) and fixed at start-up: one task at a time, 12,000 characters of context, 700 generated tokens per reply, 180 s per inference request, 40 tool calls and 14 agent iterations per task, 40 changed files and 256 KiB per written file, and inference refused when less than 2,500 MiB of memory is available (800 MiB while the model is already loaded).

## Not supported in this release

`AGENT_REMOTE_PROFILE`, `AGENT_RUNNER_*`, `AGENT_PUBLISHER_*` (set by the launcher), `AGENT_EXTERNAL_ACCESS` and similar variables belong to features that are disabled or internal. Do not set them. See [project execution](docs/PROJECT_EXECUTION.md) and [remote profile](docs/security/REMOTE_PROFILE.md).

# Operations

Everyday commands (standard local mode). Run them from the checkout; `INTERLLM_HOME` selects a different data root.

| Task | Command |
|---|---|
| Start / stop / restart | `./interllm start` · `./interllm stop` · `./interllm restart` (stop ends the API, publisher, picker **and the sandboxed model**, nothing else) |
| Status and health | `./interllm status` · `./interllm health` · `./interllm logs [api\|model\|publisher]` |
| Hardware and recommended settings | `./interllm doctor` (measured values, never hardcoded) |
| Projects | `./interllm add-project DIR` · `./interllm pick-project` · `./interllm list-projects` · `./interllm remove-project NAME [--with-history]` (deletes only InterLLM's sanitized copy and history; your original repository is never touched) |
| Accounts | `./interllm list-users` · `./interllm create-user NAME [--admin]` · `./interllm reset-password NAME` |
| Models | `./interllm models list` · `models install ID [--accept-license]` · `models select ID` · `models remove ID`, then `./interllm restart` |
| Backup / restore | `./interllm backup [--out DIR]` · stop InterLLM, then `./interllm restore FILE` |
| Repair / update / remove | `./interllm repair` · `./interllm update` (prints the steps; nothing changes silently) · `./interllm uninstall [--purge]` |
| Isolation status | `./interllm sandbox-status` (is the model sandbox available; project execution is disabled in this release) |

**Backup contents.** A consistent copy of the database (accounts, task history, reports, audit trail) plus the model selection, as a private (`0600`) tar with an embedded SHA-256. It does **not** contain your approval key, your repositories, model weights or the publisher state. Back up the approval key (`$XDG_CONFIG_HOME/interllm/approver/`) yourself, privately. `restore` verifies the checksum and the SQLite integrity, keeps the previous database next to it (`state.db.before-restore-*`) and refuses archives with unexpected members.

**Undo records.** After each successful publication the publisher keeps the previous file contents (private, last 20 publications) so you can ask for a signed undo. They are removed when the undo is applied or when newer records push them out. `uninstall --purge` deletes them with the rest of the state.

**Resource behaviour.** Tasks are admitted only when MemAvailable minus a desktop reserve (`max(2 GiB, 25 % of RAM)`) leaves room; otherwise they wait or are refused with the measured reason. One inference task runs at a time.

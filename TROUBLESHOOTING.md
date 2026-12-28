# Troubleshooting

Start with `./interllm doctor` (prerequisites and measured resources), `./interllm status` and `./interllm logs`.

| Symptom | Cause and fix |
|---|---|
| `Run ./install.sh first` | InterLLM is not installed for this user. Run `./install.sh`. |
| Installer says prerequisites are missing | It prints the exact command for your distribution. Run it yourself, then re-run `./install.sh`. The installer never installs system packages. |
| `./install.sh --dry-run` says the sandbox cannot be created | bubblewrap needs unprivileged user namespaces. Arch/Debian: check `sysctl kernel.unprivileged_userns_clone` and `user.max_user_namespaces`. Ubuntu 24.04+: AppArmor may restrict them (`kernel.apparmor_restrict_unprivileged_userns`); changing that is a system decision you must make yourself. Without the sandbox the model does not start. |
| The UI says the model is unavailable | `./interllm logs model`. Usual causes: no model installed (`./interllm models install qwen2.5-coder-1.5b-q4km`), no llama.cpp build (re-run `./install.sh`), or the sandbox cannot be created. The model is **never** started unsandboxed unless you set `INTERLLM_MODEL_SANDBOX=off` yourself. |
| Tasks wait or are refused for memory | `./interllm doctor` shows the measured reason. Close applications or use the smaller model. |
| The model stopped responding mid-task | The task fails with a plain message and nothing is changed. Check `./interllm logs model`, run `./interllm restart` and try again. |
| **Choose folder** does nothing | The chooser needs a graphical session with `zenity` or `kdialog`; otherwise use `./interllm add-project DIR`. The confirmation always appears on this computer. |
| `add-project` says a directory is "already added" after you removed it | Only if the project still exists (`./interllm list-projects`). A project removed with `remove-project` can be added again; its history is deleted only with `--with-history`. |
| `add-project` refuses a directory | Home, system and InterLLM directories are not allowed; pick a project folder. A name or path that is already registered must be removed first (`./interllm remove-project NAME`). |
| Approval refused: `original repository changed since the snapshot` | The project changed after the task started (for example you edited it in your editor). Nothing was written. Run `./interllm refresh-project NAME`, then start a new task. |
| `refresh failed: source repository identity changed` | You replaced the project directory (for example deleted it and cloned it again). InterLLM pins the directory it registered by its path, device and inode number. Run `./interllm remove-project NAME --with-history`, then `./interllm add-project DIR`; you confirm the directory again and it is re-pinned. If you replaced the directory and saw no such message, the filesystem may have reused the old inode number, which the pin cannot detect (see the [threat model](docs/THREAT_MODEL.md)); a replacement with different files is still caught when a change is signed or published, because the original is checked against the task's snapshot. |
| The assistant does not see my latest edits, or proposes something that already exists | Its working copy is older than your project. Run `./interllm refresh-project NAME`. |
| Approval refused: `approval has expired` | Signatures last at most 30 minutes. Sign the proposal again. |
| Undo refused: `was changed after publication` | Deliberate: undo never overwrites later edits. Revert those files yourself. |
| HTTP 421 | The `Host` header is not `127.0.0.1`/`localhost` (DNS-rebinding protection). Use `http://127.0.0.1:8100/`. |
| Tests and builds are not run | By design in this release; see [project execution](docs/PROJECT_EXECUTION.md). Nothing is run on your computer instead. |
| Port 8100 busy | Another program uses it. Stop it, or set `INTERLLM_PORT` and restart. InterLLM never kills processes it did not start. |
| `rm -rf` fails on the installed runtime | It is read-only on purpose. Use `./interllm uninstall`. |
| Forgot the login password | `./interllm reset-password NAME`. An approval key cannot be recovered; create a new one only after removing the old record deliberately. |
| Lost executable permissions after a download | Run `bash install.sh` and `python3 interllm ...`, or `chmod +x install.sh interllm`. |

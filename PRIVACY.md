# Privacy

InterLLM is designed so that your code never leaves your computer.

- **Local inference.** Prompts, file contents and replies go only to the language model that runs on your own machine, inside a sandbox with no network access. No cloud AI provider is used or needed.
- **No telemetry.** The application sends no analytics, crash reports or update checks.
- **Network use.** Only the installer (package registries, the pinned model host, the llama.cpp source repository) and `./interllm models install` download anything, and only when you run them. After installation and a model download, InterLLM works offline.
- **What is stored, and where.** Everything lives under your own user directories (`~/.config/interllm`, `~/.local/share/interllm`, `~/.local/state/interllm`, `~/.cache/interllm`, all mode `0700`, or under `INTERLLM_HOME` if you set it): your account (a password hash, never the password), the sanitized copies of registered projects, task history and reports, the audit trail, logs, model files, and your approval key (passphrase-protected).
- **What is filtered.** Private keys, `.env` files, credential stores, cloud and SSH configuration and similar files are not imported, shown, indexed, sent to the model or put into reports. Filtering is pattern-based and cannot catch everything; do not register directories that contain secrets.
- **Reports and exports** contain your prompts, diffs and file names. Treat them like source code and check them before sharing.
- **Backups** (`./interllm backup`) contain your database (accounts, task history, reports) and are created with private permissions. They do not contain your approval key, your repositories or model files.
- **Removal.** `./interllm uninstall` keeps your data; `./interllm uninstall --purge` deletes it after you type a confirmation phrase.

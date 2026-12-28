# Installation

InterLLM installs for **your own user**. The installer refuses to run as root, never calls `sudo`, installs no system packages, touches no Docker, firewall, user or group, and never pipes a download into a shell.

## Requirements

| Need | Minimum | Notes |
|---|---|---|
| Operating system | Linux x86-64 | **Tested on Arch Linux only.** Other distributions are expected to work but have not been verified; macOS and Windows are not supported |
| Python | 3.12 or newer, with `venv` and `pip` | Used for the backend (tested with 3.14) |
| Node.js and npm | Node 20.19+ (or 22.12+) | Builds the web interface once from the lock file (tested with Node 26) |
| Git, CMake, Make, a C++ compiler | any recent version | Builds the pinned llama.cpp server. Skip with `--no-llama` if you provide your own build |
| bubblewrap (`bwrap`) | with unprivileged user namespaces | Sandboxes the model. **Without it the model does not start** |
| Memory | 8 GiB total recommended; about 3 GiB free for the default model | A task is refused with a clear message when too little memory is free |
| Disk | about 5 GiB free | Source build, web dependencies, the 1.1 GiB model and your data |
| CPU | 4+ cores recommended | CPU inference. A GPU is not used by the default build |
| Folder chooser (optional) | `zenity` or `kdialog` | Without one, use `./interllm add-project DIR` |
| PDF export (optional) | any browser | Markdown, JSON and HTML reports are produced by the application; for PDF use **Print / Save PDF** in your browser. No PDF library is installed |

Internet access is needed **only while installing** (Python and npm packages, the llama.cpp source and the model file). Afterwards InterLLM works offline.

### Install the prerequisites (you run these; the installer never does)

| Distribution | Command |
|---|---|
| Arch Linux | `sudo pacman -S --needed python nodejs npm git cmake base-devel bubblewrap zenity` |
| Debian / Ubuntu | `sudo apt install python3 python3-venv nodejs npm git cmake build-essential bubblewrap zenity` |
| Fedora | `sudo dnf install python3 nodejs npm git cmake gcc-c++ make bubblewrap zenity` |

Check your Node version (`node --version`). Debian and Ubuntu package repositories often ship an older Node: install a current one from [nodejs.org](https://nodejs.org/) or a version manager if it is below 20.19. On Ubuntu 24.04 and newer, unprivileged user namespaces can be restricted by AppArmor; if `./install.sh --dry-run` reports that a sandbox cannot be created, see [Troubleshooting](TROUBLESHOOTING.md).

## Install

```sh
git clone https://github.com/0xsimaa/Inter_LLM.git
cd Inter_LLM
./install.sh --dry-run      # optional: shows what is installed, what is missing and the exact commands
./install.sh                # asks once, then runs the plan
./interllm init             # your account and your approval key
./interllm start            # then open http://127.0.0.1:8100/
```

Or in one line: `./install.sh && ./interllm init && ./interllm start`.

If you downloaded a release archive instead of cloning, extract it and run the same commands inside the extracted directory. If your download tool removed the executable bit, run `bash install.sh` and `python3 interllm ...`, or restore it with `chmod +x install.sh interllm`. Paths that contain spaces are supported.

### What the installer does

Each step is idempotent and recorded, so you can re-run `./install.sh` after an interruption or an upgrade and it only redoes what changed.

1. **Detect** your system and report missing prerequisites with the exact command for your distribution.
2. **Layout:** create private directories ([Configuration](CONFIGURATION.md) lists them).
3. **Python environment** from `backend/requirements.lock` with `--require-hashes` and wheels only.
4. **Web interface** build from `package-lock.json` with install scripts disabled.
5. **Runtime:** a read-only, versioned copy of the application, switched atomically, so editing your checkout can never change the program that is running.
6. **llama.cpp** built from a pinned commit (several minutes).
7. **Model** download of the pinned default model, written to a `.part` file, resumable, and verified against a pinned SHA-256 before it becomes visible.

Options: `--dry-run`, `--no-model`, `--no-llama`, `--skip-frontend`, `--yes`, `--json`.

### First run

`./interllm init` asks for a user name and password for the web interface, and a **separate passphrase (12+ characters) for your approval key**. Passwords are never taken from command-line arguments. Both are private to you; there are no default credentials.

## Upgrade

```sh
git pull --ff-only          # or extract the new release archive over a fresh directory
./install.sh --yes
./interllm restart
```

Upgrades install a new read-only runtime and keep the previous one for rollback. Accounts, approval keys, registered projects, history and models are never deleted by an upgrade. Back up first if the data matters: `./interllm backup`.

## Uninstall

```sh
./interllm uninstall            # removes the program, virtualenv, caches, logs and llama.cpp build; KEEPS accounts, key, projects and models
./interllm uninstall --purge    # also deletes your data, after you type a confirmation phrase
```

Your own project directories are never touched by either command.

## Where things go

See [Configuration](CONFIGURATION.md#where-files-live).

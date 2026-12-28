# InterLLM v0.7.0-beta

**First public beta of a local-first AI coding assistant.** It runs a small language model on your own computer, lets you describe a change in plain English, shows the result as a diff, and changes your project only after you sign that exact diff with your own key.

## Highlights
- 100 % local: model, code and prompts stay on your computer. No cloud AI, no telemetry, localhost only.
- The model runs in a bubblewrap sandbox with no network and no access to your files except a sanitized copy.
- Human-signed approvals, partial approval, signed undo, detailed reports (Markdown, JSON, HTML).
- Installer for your own user account: no `sudo`, no system changes.

## Requirements
Linux x86-64 (verified on Arch Linux), Python 3.12+, Node 20.19+, Git, CMake, a C++ compiler, bubblewrap with user namespaces, about 3 GiB free RAM and 5 GiB of disk. See [INSTALLATION.md](INSTALLATION.md).

## Install
```sh
git clone https://github.com/0xsimaa/Inter_LLM.git && cd Inter_LLM
./install.sh && ./interllm init && ./interllm start
```
Then open <http://127.0.0.1:8100/>.

## Known limitations
- Small models make mistakes. On this project's own editing evaluation the default model got about 84 % of 44 tasks right; always review the diff. No accuracy is guaranteed.
- Project execution is disabled: tests and builds are never run. Syntax checks are not test results.
- Verified on one Linux distribution and one machine class. Other distributions may need changes.
- Remote access and multi-user hosting are not supported.

## Security
Report vulnerabilities privately through GitHub's private vulnerability reporting for this repository (see [SECURITY.md](SECURITY.md)). Do not open public issues for vulnerabilities and never post secrets.

## Checksums
Verify downloads with `sha256sum -c SHA256SUMS`.

## License
MIT, Copyright (c) 2026 Mahaavia Imran ([LICENSE](LICENSE)). Third-party licences: [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

# Project execution and sandboxing

Two different things are called "sandbox" in this project.

1. **Model sandbox (supported).** `scripts/model_sandbox.py` starts the llama.cpp server inside bubblewrap with `--unshare-all`, no capabilities, an empty temporary home, read-only model files and only a private Unix socket. The model cannot reach the network, your home directory, your repositories, your approval key or the application's data. `./interllm sandbox-status` and the installer check that an unprivileged sandbox can be created on your computer. If it cannot, the model is not started.
2. **Project execution (disabled in this release).** Running a project's tests, builds or scripts would execute code that you did not write, possibly code a language model wrote. This release never does that on your computer. The `run_tests`, `run_build` and similar tools return `BLOCKED`, reports say "Tests and builds were not run", and there is no fallback.

The repository contains an unfinished design for a container-based execution sandbox (`backend/runner`). It needs a separately provisioned, administrator-installed worker and is **not installed, started or supported** by the installer. It is listed on the [roadmap](../README.md#roadmap).

What InterLLM does instead: it checks that edited Python files parse, that existing definitions were preserved, that nothing was duplicated and that the requested change is present. These are syntax and plausibility checks. **They are not tests and are never reported as tests.** Run your project's own tests yourself after approving a change.

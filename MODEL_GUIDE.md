# Model guide

InterLLM runs a language model **on your own computer** with [llama.cpp](https://github.com/ggml-org/llama.cpp). It uses your CPU, RAM and disk; nothing is sent to a cloud service, and no account is needed.

## Supported models

The catalogue is pinned in [`scripts/model/models.json`](scripts/model/models.json). Every download uses a fixed Hugging Face revision and is verified against a pinned SHA-256 before it is made visible.

| Id | File | Size | Licence | Memory | Notes |
|---|---|---|---|---|---|
| `qwen2.5-coder-1.5b-q4km` (default) | `qwen2.5-coder-1.5b-instruct-q4_k_m.gguf` | 1.04 GiB | Apache-2.0 | about 3 GiB free | Fits ordinary laptops. Best for small, precise edits |
| `qwen2.5-coder-3b-q4km` | `qwen2.5-coder-3b-instruct-q4_k_m.gguf` | 1.96 GiB | Qwen Research License (not Apache-2.0) | about 5 GiB free | Larger; install requires `--accept-license` after you read the terms. **Not evaluated by this project** |

Weights are not redistributed by this repository. You can also put your own GGUF file into the models directory; it appears as `local:NAME.gguf`, marked unverified, and is accepted only if it has a valid GGUF header.

## Manage models

```sh
./interllm models list
./interllm models install qwen2.5-coder-3b-q4km --accept-license
./interllm models select qwen2.5-coder-3b-q4km
./interllm restart                  # the selection is loaded at start-up
./interllm models remove qwen2.5-coder-3b-q4km
```

The same actions are available under **Model Management** in the web interface, which also shows hardware facts and whether the model is running isolated.

## What the model can and cannot do

The default model is small. In this project's own evaluation on fresh, unseen editing tasks it produced a correct, complete change on about **84 % of 44 tasks** (three sets: 86 %, 73 % and 91 %; the sets are small, so treat the figures as rough). See [the measurements](docs/benchmarks/MODEL_RELIABILITY_2026-12-28.md), including the failures.

- It is good at: adding a function or method to a named file, short docstrings and README sections, small explicit fixes.
- It is weak at: long-range reasoning, large refactors, changes that need knowledge of many files, subtle bugs, and anything that needs running the code.
- It can write plausible but wrong code. **Always read the diff.** Keep humans in the loop; this is why approval needs your signature.
- It does not run your code or tests in this release.

## Tips

1. Name the file and the thing to change; say what must stay untouched.
2. Ask for one change at a time. Split big requests.
3. If a task ends with `NOT COMPLETE` or "no changes were made", rephrase more concretely instead of retrying the same text.
4. Close memory-hungry applications before long tasks. Check `./interllm doctor` for the measured admission decision.

## Isolation

The model server runs under bubblewrap with no network, an empty home and read-only weights, reachable only through a private Unix socket (see [project execution and sandboxing](docs/PROJECT_EXECUTION.md)). `./interllm logs model` shows its log.

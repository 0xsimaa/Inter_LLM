# Hardware requirements and measured performance

InterLLM runs a language model on your CPU. The numbers below were **measured** on one machine class and are a guide, not a promise. Your results depend on your CPU, memory pressure and what else is running.

## Requirements

| Resource | Minimum | Comfortable |
|---|---|---|
| CPU | x86-64, 4 cores (AVX2 strongly recommended) | 8 threads or more |
| RAM | about 3 GiB **free** when a task starts | 8 GiB or more in total |
| Disk | about 5 GiB (model 1.04 GiB, build and runtime about 3 GiB) | 10 GiB |
| GPU | not used by the default build | |
| OS | Linux with unprivileged user namespaces (bubblewrap) | |

InterLLM measures free memory before it starts a task. When less than the configured floor is available (2.5 GiB while the model is not loaded, less once it is resident) the task waits or is refused with a plain explanation instead of freezing your computer. Close browsers or other large programs if tasks wait.

## Default model

| Item | Value |
|---|---|
| Model | Qwen2.5-Coder-1.5B-Instruct |
| Quantization | Q4_K_M (GGUF) |
| File size | 1,117,320,768 bytes (1.04 GiB), SHA-256 verified at install |
| Licence | Apache-2.0 |
| Engine | llama.cpp, pinned commit, built from source for your CPU, run inside a bubblewrap sandbox |

A 3B model is in the catalogue (Qwen Research License, accept its terms first). It needs more free memory than the reference machine had and **was not evaluated**.

## Measured on the reference machine

Reference machine: a 4-core / 8-thread Intel laptop CPU with AVX2 and no GPU, 15.7 GiB RAM of which roughly 2 to 5 GiB were free (a desktop with a browser and other programs was running), no swap. Release candidate installed from the extracted release files into a new application home on 2026-12-28.

| Measurement | Result |
|---|---|
| Peak memory of the model process | **1.9 GiB** (1,924 MiB) over 15 benchmark tasks |
| Generation speed | **about 6 tokens/s** on average (3.7 to 7.6 tokens/s across tasks) |
| Typical task | **median 15 s** for a small single-file change; about 40 to 60 s when two files are edited; occasionally minutes when memory was tight and the task was held back |
| Prompt size | 500 to 5,000 tokens per task |
| Build time of llama.cpp | about 30 minutes on 3 parallel jobs |
| Model download | about 1.1 GB |

## Quality

See [docs/benchmarks/MODEL_RELIABILITY_2026-12-28.md](benchmarks/MODEL_RELIABILITY_2026-12-28.md). In short: on three fresh sets of editing tasks the default model produced a correct reviewable change in 37 of 44 tasks (84.1 %, wide uncertainty), failures included wrong placement, half edits and ignoring "do not modify" instructions. On the small bundled 15-run benchmark (five tasks, three repeats; used during development, so **not independent**) the final code succeeded 15 of 15 times. A real change always needs your review.

## Reproduce

```sh
./interllm doctor                     # measured hardware and the admission decision
BENCH_USER=... BENCH_PASS=... BENCH_PROJECT=shop python3 scripts/bench/model_bench.py 3
```
The benchmark rejects every proposal; it never changes a project. See [eval/README.md](../eval/README.md) for the frozen task sets.

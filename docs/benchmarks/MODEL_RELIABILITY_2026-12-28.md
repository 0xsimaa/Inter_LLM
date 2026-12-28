# Model reliability work and results (development measurements, 2026-12-28)

Model: Qwen2.5-Coder-1.5B-Instruct Q4_K_M, sandboxed llama.cpp, CPU only (4 cores), real inference in every run below. The 3B model was **not** loaded: the host has 3.5–5 GiB
of free memory and no swap. No model-written code was executed anywhere: grading is static (parse + AST inventory + pattern checks).

## Starting point (earlier today, `model_bench_2026-12-28.json`)
12 / 15 = 80 % overall, **multi-file 1 / 3**. Failure classes: wandering tool loops, edits at the wrong place or indentation, invented or duplicated methods, no verification that
the requested thing exists, half-edits from truncated JSON, no multi-file plan.

## What changed
| Area | Change |
|---|---|
| Multi-file planning, tool selection | `backend/app/planner.py`: for plain editing requests the platform derives targets (named paths, README, or the files that define named identifiers), splits the request into per-file clauses, classifies each step (insert / replace / docs / cli / create) and offers only that kind's tools. Requests that need execution (run, debug, failing, build errors) or are read-only keep the general loop. |
| Context retrieval / ranking | per step: the target file numbered (long files keep the head, tail and the neighbourhood of every definition and named symbol) plus bounded excerpts of related files; read-only questions that name files get those files inline in one direct step. |
| Patch correctness | the platform computes *where* code goes (end of the right class, before `if __name__`, after the last field, inside the dispatch chain) and re-indents the model's code; a body-only replacement keeps its `def` line; `replace_lines` refuses to remove or move a definition (qualified names), refuses code that does not parse, refuses no-ops. New `.py` files must parse. Prompt wrapper tags the model sometimes copies into files are stripped at the edges only. |
| Preservation, duplicate prevention | identical or already-present inserts are refused; duplicate definitions refused; a subcommand may be registered once per insert; `self` slips on plain functions / methods repaired from the signature the request states. |
| Completion verification | after every edit the platform checks what the request named (definition present with the requested parameter names, text, value, subcommand) and feeds back "still missing: …"; a step that cannot be completed is reported as `NOT COMPLETE` in the report, never as success. |
| Malformed model replies | tolerant parser (code fences, prose around the object, trailing commas, single quotes) with literal parsing only; a **truncated** reply is never completed (half an edit is never applied); a newline inside a Python string literal is repaired only if that makes the code parse; bounded strikes per step instead of failing the whole task. |
| Memory admission | a lower free-memory floor applies while the model is already resident (it was refusing work with 2.4 GiB free). |

## Evaluation design (no tuning on the final cases)
* **dev** (12 tasks, fixture `dev_inventory`): the only set used for tuning.
* **held-out** (24 tasks, fixtures `heldout_library`, `heldout_textkit`): frozen by hash *before any run* (`eval/HELDOUT_FREEZE.sha256`, includes the grader), run **once**.
* **round 2** (12 tasks, new fixture): written after the held-out result, frozen (`eval/ROUND2_FREEZE.sha256`), run once, after the first round of fixes.
* **round 3** (12 tasks, new fixture): written after round 2, frozen (`eval/ROUND3_FREEZE.sha256`), run once, on the code state listed below.
* Every task has a hand-written reference answer that the grader must accept and a no-op that it must reject (`backend/tests/test_eval_checks.py`). The grader checks: expected files and operations, parse,
  no duplicate definitions, every pre-existing definition preserved (AST), non-trivial bodies, parameter counts, task-specific patterns.

## Results (all runs are on this host, one run per cell unless stated)
| Measurement | Code state (planner / orchestrator / tools, sha256 prefix) | Editing tasks | All tasks | Notes |
|---|---|---|---|---|
| Held-out, first and only run | `ae42c629…` / `20d9ba98…` / `5a1b4afe…` | **19 / 22 = 86.4 %** | 21 / 24 = 87.5 % | failures: noun "run" disabled the planner (t01); per-file expectations not scoped, `self` on a plain function (h11); docs step did not require the named identifier (h04) |
| Round 2 (fresh) | `aa666ed6…` / `4893fb94…` / `5a1b4afe…` | **8 / 11 = 72.7 %** | 8 / 12 = 66.7 % | 2 of the 3 editing misses are **grader false negatives** (a correct loop-based sum rejected by a `sum(` pattern; `field(default=0)` rejected by a regex) - counted as failures here; 1 real failure (`item['calories']` on a dataclass); the explain failure was real (answer ignored the named file). Also found a real platform defect: a body-only `replace_lines` was refused forever (fixed afterwards). |
| Round 3 (fresh) | `d2bcdc11…` / `85cbc89a…` / `5a1b4afe…` | **10 / 11 = 90.9 %** | 11 / 12 = 91.7 % | the miss: the model copied the prompt's `<untrusted>` wrapper tags into a new test file (fixed afterwards: edge-stripping and a parse check on new `.py` files) |
| Dev (tuned on, **not** evidence of generalisation) | final | 24 / 24 (2 repeats) | 24 / 24 | regression check only |

95 % Wilson intervals: held-out 66.7–95.3 %, round 2 43.4–90.3 %, round 3 62.3–98.4 %; the three measurements pooled (different code states, so only indicative): 37 / 44 = 84.1 % (70.6–92.1 %).

## Honest reading
* The ≥ 90 % target was **reached on one fresh sample (round 3, 10 / 11)** and **not** on the other two fresh samples. With 11–22 tasks per sample the interval is wide; this is not a demonstration that the true rate is ≥ 90 %.
* Round 2 and round 3 differ in code state *and* in tasks, so the improvement between them is suggestive, not proven. Round 2's low score is partly caused by grader patterns that were too narrow (kept as failures, not re-graded).
* Fixes made after round 3 (wrapper-tag stripping, parse check for new files, signature repair, subcommand de-duplication) have unit tests and a dev regression run but **no fresh-task measurement**.
* "Supported basic editing tasks" means: add a function / method / field / constant, change a default or a function body, document in the README, add a subcommand, create a small test file, in files of at most a few hundred lines, in Python projects. Larger refactors, cross-file semantics (for example using the right attribute names of another file's class) and anything that needs running code are **not** claimed.
* Every measured change still went through the unchanged review: nothing is applied without a human signature, and a step the platform cannot verify is labelled `NOT COMPLETE`.

The raw result files are not included in the repository. Reproduce: `eval/README.md`, `sha256sum -c eval/*_FREEZE.sha256`.

## Addenda

* The development-set task d08 had its expected pattern loosened after a false negative of the grader (the answer was correct). The dev set is a tuning set and is not part of any claim above.
* Fixes made after round 3 (prompt-marker stripping, create-file parse check, signature normalisation, duplicate-subcommand repair, the analysis step, replace alignment) were **not re-measured on fresh tasks**. The round 3 figure was taken before them.
* The 15-run demonstration suite (`scripts/bench/model_bench.py`, 3 repeats of 5 tasks on the small `shop` project) was re-run on the final code: **15/15** (was 12/15) during development, median wall time 10.2 s, peak model memory 1.46 GiB. This suite was used while developing, so it is **not** an independent measure. Raw results: `model_bench_final_2026-12-28.json`.
* After the last measurement three unused local variables and imports were removed (no behaviour change; the full test suite passes).
* The 3B model was not loaded (insufficient free memory).
* **Re-run for the 0.7.0-beta public release** (fresh installation from the release files, same model): the same suite scored **15/15** after the imported copy was refreshed, median 15.3 s per task, mean 6.0 tokens/s, peak model memory 1.9 GiB. A first run scored 8/10 because the test had changed the original outside InterLLM and the imported copy was stale; that exposed the need for `./interllm refresh-project`. This suite was used while developing, so it shows no more than that nothing regressed.

# Model evaluation sets

| set | fixtures | tasks | purpose |
|---|---|---|---|
| `dev_tasks.json` | `fixtures/dev_inventory` (and the earlier `shop` project of `scripts/bench/model_bench.py`) | 12 | used while improving prompts, retrieval, tools and recovery |
| `heldout_tasks.json` | `fixtures/heldout_library`, `fixtures/heldout_textkit` | 24 | **never used for tuning**; run once on the final code |

`HELDOUT_FREEZE.sha256` records the hashes of the held-out tasks, their fixtures AND the grader (`scripts/bench/eval_checks.py`) as they were before any tuning against the dev set. Verify with `sha256sum -c eval/HELDOUT_FREEZE.sha256`; a change to any of them after the freeze must be explained in the published results.

The grader is static and strict (see its docstring): no model-written code is executed. It checks expected files and operations, parsing, duplicate definitions, preservation of everything the task did not allow to change, non-trivial bodies, required constructs and defaults, required text, and for analysis tasks that the answer mentions what it must. Every editing task has a hand-written reference answer in `backend/tests/test_eval_checks.py` that passes, and a no-op answer that fails.

Run: `scripts/bench/eval_runner.py TASKS.json [--repeats N]` against a running standard-mode instance (see the script header).

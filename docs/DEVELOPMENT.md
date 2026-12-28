# Development

```text
backend/app/        FastAPI application (config, db, security, safefs, snapshots, tools, planner, orchestrator, main, cli, ...)
backend/publisher/  restricted publisher and the human approval tool
backend/runner/     experimental, disabled execution runner (not supported)
backend/tests/      pytest suite (no model, network or administrator rights needed)
frontend/src/       React + TypeScript UI (Vite)
scripts/            installer, the command-line tool, model tooling, benchmarks, release tooling
eval/               frozen model-evaluation task sets
```

Trust boundaries in code: `safefs` (every path), `tools.Gateway` (every model action), `publisher.core.Publisher` (the only code that writes an original repository; a separate process, signed bundles).

Run the UI in development mode with `cd frontend && npm run dev` (it proxies `/api` to the API; start the API on that port or edit `vite.config.ts`). Real-browser acceptance tests are in `frontend/e2e/` and need an installed instance (see the header of `frontend/e2e/local.mjs`). Model evaluation: [eval/README.md](../eval/README.md).

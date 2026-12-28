# Contributing

Thanks for your interest. InterLLM is a small, security-sensitive project, so changes are reviewed carefully.

## Before you start

- Open an issue (bug report or feature request) for anything larger than a small fix, so the direction can be agreed first.
- **Do not put secrets or private data in issues or pull requests**: passwords, approval keys, tokens, `.env` files, private repository contents, prompts with sensitive data, unredacted logs or personal file-system paths.
- Report vulnerabilities privately; see [SECURITY.md](SECURITY.md).

## Set up

```sh
python3 -m venv .venv
.venv/bin/pip install --require-hashes --no-deps -r backend/requirements.lock
(cd frontend && npm ci --ignore-scripts)
```

## Check your change

```sh
.venv/bin/python -B -m pytest backend/tests -q          # backend tests
(cd frontend && npm run typecheck && npm run build)     # frontend
python3 -I -B scripts/release/scan_secrets.py           # no secrets, personal paths or addresses
python3 -I -B scripts/release/check_docs.py             # Markdown links
```

The tests must not need a model, network access or administrator rights. Tests that use the real model are separate (`scripts/bench/`).

## Rules that tests enforce

- The `app` package never imports the publisher; the web application has no write path to original repositories.
- The model gets no unrestricted shell and cannot execute project code.
- The protected-file policy lives only in `backend/app/protected.py`; changes may add rules, never silently remove them.
- Never weaken a control to make a test pass; add a test that fails without your fix.
- No secrets, personal paths or e-mail addresses in the tree.

## Pull requests

Keep them focused, describe what changed and why, list what you ran, and note any user-visible or security-relevant effect. By contributing you agree that your contribution is released under the project's licence.

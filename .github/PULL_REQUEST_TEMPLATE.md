## What and why

<!-- One or two sentences. Link the issue if there is one. -->

## Checklist

- [ ] Backend tests pass (`.venv/bin/python -B -m pytest backend/tests -q`)
- [ ] Frontend type check and build pass (`cd frontend && npm run typecheck && npm run build`)
- [ ] `python3 -I -B scripts/release/scan_secrets.py` and `scripts/release/check_docs.py` pass
- [ ] I did not weaken a security control, or I explained why in this description
- [ ] Documentation and `CHANGELOG.md` are updated where behaviour changed
- [ ] This PR contains **no** secrets, approval keys, private repository content, personal paths or unredacted logs

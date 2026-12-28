# API reference

All routes are under `/api`, JSON, cookie session (`sid`, HttpOnly, SameSite=Strict). Non-GET requests need `X-CSRF-Token` (returned by login / `GET /auth/me`), a same-origin `Origin`, and a `Content-Length` ≤ 64 KiB. 240 req/min per IP; 8 login attempts per 5 min per IP+user.

| Method & path | Purpose | Access |
| --- | --- | --- |
| `POST /auth/login`, `POST /auth/logout`, `GET /auth/me` | session | — / user |
| `GET /projects`, `POST /projects` `{name,path}` | list / register a **sanitized import** (`path` is an import name or absolute path under `AGENT_IMPORT_DIR` carrying the publisher's marker; originals are refused) | user / admin |
| `GET /imports` | sanitized imports available to register (names only) | admin |
| `POST /projects/{id}/permissions` `{username,level}` | grant read/submit/approve | admin |
| `POST /tasks` `{project_id,prompt,max_iterations?}` | submit | submit |
| `GET /tasks`, `GET /tasks/{id}` | list / status | read |
| `POST /tasks/{id}/cancel` | cancel | submit |
| `GET /tasks/{id}/events?after=` , `GET /tasks/{id}/stream` | events (JSON) / Server-Sent Events | read |
| `GET /tasks/{id}/review` | diff, risks, validation | read |
| `GET /tasks/{id}/proposal[?paths=a,b]` | the exact proposal a human must review and sign **locally** (carries no authority). With `paths` it is a **partial** proposal with its own digest | approve |
| `POST /tasks/{id}/approve` `{digest, approval, paths?}` | `approval` = Ed25519 approval produced by `python -m publisher.approver sign`; without it → 422; invalid/expired/untrusted → 409 and the task stays reviewable | approve |
| `POST /tasks/{id}/reject` `{digest}` | reject; repository untouched | approve |
| `GET /tasks/{id}/report` | final report | read |
| `GET /tasks/{id}/undo-proposal`, `POST /tasks/{id}/undo` `{approval}` | reverse change set of a published task; refused if any file was edited after publication; applying it needs a fresh human signature | approve |
| `GET /tasks/{id}/export?format=md\|json\|html` | server-rendered report; HTML is escaped, script-free and served with `default-src 'none'` | read |
| `POST /projects/{id}/index`, `GET /projects/{id}/search?q=&kind=content\|symbol\|file` | incremental SQLite FTS5 index of the sanitized copy (protected paths are never indexed) and bounded search | read |
| `GET /projects/{id}/files[?path=]`, `POST /desktop/choose`, `GET /desktop/choice` | explorer preview / native folder chooser (confirmation happens in a terminal prompt on this computer) | user / admin |
| `GET /system/hardware` | measured CPU/RAM/disk and the current admission decision (reduced detail for non-admins) | user |
| `GET /models`, `POST /models/select`, `POST /models/remove`, `POST /model/unload` | model inventory and management by catalogue id (no request can name a path). Installing is a CLI action | user / admin |
| `GET /auth/status`, `POST /auth/change-password` | first-run status / password change (ends other sessions) | — / user |
| `GET /system/health`, `GET /settings` | health/resources/sandbox checks, effective limits | user |
| `POST /settings/model`, `GET /audit` | model name+endpoint, audit log | admin |

There is deliberately no endpoint that executes a command, takes a host path for execution, or talks to Docker.

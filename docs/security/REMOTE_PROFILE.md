# Remote profile (experimental, disabled, NOT supported in 0.7.0-beta)

**Status:** the application-level controls exist and are tested in an isolated loopback environment. The project does **not** open a port, create a tunnel,
touch a router or firewall, or provide TLS termination. Reaching InterLLM from another machine remains an operator decision made outside this repository.
Nothing in the default installation changes: `AGENT_REMOTE_PROFILE` is unset and the service listens on loopback only.

## What it enforces when `AGENT_REMOTE_PROFILE=1`
| Control | Behaviour |
|---|---|
| Start-up validation (`app/mfa.py: validate_remote`) | The service **refuses to start** unless: `AGENT_COOKIE_SECURE=1`; `AGENT_ALLOWED_HOSTS` names at least one non-loopback host and has no wildcard; `AGENT_SESSION_TTL_S` ≤ 3600. |
| Second factor | Every account must have TOTP (RFC 6238, SHA-1, 6 digits, 30 s, ±1 step). An account without one cannot log in (HTTP 403 with the enrolment instruction). |
| Replay | A time-step is accepted once (`last_counter`); a reused code is refused. |
| Recovery | 8 one-time recovery codes, stored only as SHA-256 hashes, shown once at enrolment, each usable once and audited. |
| Failure messages | A wrong password, wrong code and unknown user all return the same `invalid credentials`. Login throttling applies to every attempt. |
| Host allow-list, secure cookie, strict SameSite, CSRF, CSP | Already part of the product; the profile makes the secure cookie and a named host mandatory. |
| Enrolment / removal | Local only: `./interllm mfa-enroll NAME` and `./interllm mfa-remove NAME` (removal ends that user's sessions). There is no network endpoint to enrol or disable a factor. |

## What it does not do (be explicit)
* **No TLS termination.** Put a trusted reverse proxy or the ASGI server's TLS options in front, with a certificate you control. Plain HTTP must never be exposed.
* **No WebAuthn / passkeys.** Only TOTP is implemented.
* The TOTP secret is stored in the 0600 state database (needed to verify codes). A copy of that database, or of a backup, is a copy of the second factor; protect and encrypt backups.
* No IP allow-listing, no geo or device policy, no account-lockout beyond the throttle.
* The sandbox, approval and publisher rules are unchanged: approval still requires the human's own Ed25519 key on the host, never a browser session.
  A remote session can propose work; it cannot approve or publish it.

## Evidence (isolated, my own loopback process, throwaway data, self-signed certificate, synthetic account)
`backend/tests/test_remote_profile.py` (10 tests): RFC 6238 vectors, window, replay, recovery, enrolment CLI, unsafe-configuration refusals, default-off.
Live check over TLS on 127.0.0.1 with `--resolve` to a test host name: no factor enrolled → 403 with instruction; password only → 401; wrong code → 401; correct code →
200 with `HttpOnly; Secure; SameSite=strict; Max-Age=1800`; replayed code → 401; a foreign `Host` → 421 `host not allowed`; unsafe settings → start-up refused. The listener was stopped afterwards.
This is configuration testing, not a penetration test, and says nothing about a real internet deployment.

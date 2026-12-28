from __future__ import annotations

STATES = ["QUEUED", "PLANNING", "RUNNING", "VALIDATING", "AWAITING_APPROVAL", "APPROVED", "REJECTED",
          "APPLYING", "COMPLETED", "FAILED", "CANCELLED", "TIMED_OUT"]
TERMINAL = {"REJECTED", "COMPLETED", "FAILED", "CANCELLED", "TIMED_OUT"}
_ACTIVE = {"PLANNING", "RUNNING", "VALIDATING"}
ALLOWED: dict[str, set[str]] = {
    "QUEUED": {"PLANNING", "CANCELLED", "FAILED"},
    "PLANNING": {"RUNNING", "FAILED", "CANCELLED", "TIMED_OUT"},
    "RUNNING": {"RUNNING", "VALIDATING", "AWAITING_APPROVAL", "FAILED", "CANCELLED", "TIMED_OUT"},
    "VALIDATING": {"RUNNING", "AWAITING_APPROVAL", "FAILED", "CANCELLED", "TIMED_OUT"},
    "AWAITING_APPROVAL": {"APPROVED", "REJECTED", "CANCELLED", "COMPLETED"},  # COMPLETED: analysis-only tasks with no diff
    "APPROVED": {"APPLYING", "FAILED"},
    "APPLYING": {"COMPLETED", "FAILED", "AWAITING_APPROVAL"},   # AWAITING_APPROVAL: the publisher refused a retryable approval problem (expired/invalid signature); nothing was written
}


class InvalidTransition(Exception): ...


def check(cur: str, new: str):
    if new not in ALLOWED.get(cur, set()):
        raise InvalidTransition(f"{cur} -> {new}")

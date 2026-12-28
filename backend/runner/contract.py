"""Wire contract shared by the API (client) and the runner (server). Pure data: no Docker knowledge lives here."""
from __future__ import annotations

import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

PROTO = 1
MAX_FRAME = 4 * 1024 * 1024           # one file frame (<= 2 MiB raw => ~2.8 MiB base64) plus JSON overhead
MAX_FILES = 5000
MAX_TOTAL_BYTES = 64 * 1024 * 1024
MAX_FILE_BYTES = 2 * 1024 * 1024
# Names only. The argv for each template exists solely inside the runner.
TEMPLATE_NAMES = ("python_unittest", "python_compile", "python_build")
TARGETABLE = {"python_unittest"}


def decoded_len(b64: str) -> int:
    """Exact decoded size of canonical base64 (padding included). Raises ValueError on anything non-canonical."""
    if len(b64) % 4 or not re.fullmatch(r"[A-Za-z0-9+/]*={0,2}", b64): raise ValueError("not canonical base64")
    return len(b64) // 4 * 3 - (len(b64) - len(b64.rstrip("=")))


class M(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class StatusReq(M):
    t: Literal["status"]
    force: bool = False


class ExecReq(M):
    t: Literal["exec"]
    task_id: str = Field(pattern=r"^[0-9a-f]{16}$")
    template: Literal["python_unittest", "python_compile", "python_build"]
    target: str | None = Field(None, max_length=300)
    timeout: int = Field(90, ge=1, le=90)
    nfiles: int = Field(ge=0, le=MAX_FILES)
    total_bytes: int = Field(ge=0, le=MAX_TOTAL_BYTES)


class FileMsg(M):
    t: Literal["file"]
    path: str = Field(max_length=300)
    mode: int = Field(ge=0, le=0o777)
    data: str = Field(max_length=MAX_FILE_BYTES * 4 // 3 + 16)   # base64


class CancelReq(M):
    t: Literal["cancel"]
    task_id: str = Field(pattern=r"^[0-9a-f]{16}$")


class CancelResp(M):
    t: Literal["cancel"] = "cancel"
    found: bool


class RunMsg(M):
    t: Literal["run"]


class StatusResp(M):
    t: Literal["status"] = "status"
    ok: bool
    qualified: bool
    checks: list[dict]
    templates: list[str] = []
    measured: dict = {}
    reconciled: bool = True


class ResultResp(M):
    t: Literal["result"] = "result"
    status: Literal["OK", "FAILED", "TIMED_OUT", "BLOCKED", "ERROR", "DEFERRED", "BUSY", "ABORTED", "CANCELLED"]
    exit_code: int | None = None
    output: str = ""
    truncated: bool = False
    detail: str = ""
    duration_s: float = 0.0
    shortfall_mib: int = 0
    cleanup: Literal["verified", "failed", "n/a"] = "n/a"

"""Strict, versioned attestation schema. Every field is typed; unknown fields, wrong types and missing evidence are rejected.
The runner verifies this document; it never creates or installs it (the operator does, root-owned)."""
from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field, field_validator

SCHEMA = 2
GATES = ("runtime_identity", "workload_identity", "cgroup_membership", "memory_enforcement", "pids_enforcement", "cpu_enforcement",
         "network_isolation", "fs_isolation", "security_settings", "timeout_kill", "cleanup")


class S(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Evidence(S):
    passed: bool
    facts: dict[str, int | float | str | bool] = Field(default_factory=dict)


class Attestation(S):
    schema_version: int
    created: float
    qualification_id: str = Field(pattern=r"^[0-9a-f]{16}$")
    daemon_id: str = Field(min_length=1, max_length=200)
    daemon_endpoint: str = Field(min_length=1, max_length=300)
    runtime_path: str
    runtime_args: list[str]
    runtime_manifest: dict[str, str]
    daemon_config_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    image_id: str = Field(pattern=r"^sha256:[0-9a-f]{64}$")
    kernel: str
    policy_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    evidence: dict[str, Evidence]
    templates: list[str]
    measured: dict[str, int]
    notes: list[str] = Field(default_factory=list)

    @field_validator("schema_version")
    @classmethod
    def _v(cls, v):
        if v != SCHEMA: raise ValueError(f"unknown attestation schema {v}")
        return v

    @field_validator("runtime_manifest")
    @classmethod
    def _m(cls, v):
        import re
        if not v or any(not re.fullmatch(r"[0-9a-f]{64}", h) for h in v.values()): raise ValueError("bad runtime manifest")
        return v

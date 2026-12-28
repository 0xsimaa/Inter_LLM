"""Runtime configuration. Everything security relevant is read once from the
environment by trusted code; nothing here is reachable from model output."""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path


def _int(name: str, default: int) -> int:
    return int(os.environ.get(name, default))


def app_version() -> str:
    """The release version, read from the VERSION file shipped next to backend/ (single source of truth)."""
    try: return (Path(__file__).resolve().parents[2] / "VERSION").read_text().strip() or "unknown"
    except OSError: return "unknown"


@dataclass(frozen=True)
class Limits:
    # Conservative resource baseline for a typical personal computer.
    snapshot_bytes: int = 64 * 1024 * 1024
    snapshot_file_bytes: int = 2 * 1024 * 1024
    snapshot_files: int = 5000
    workspace_bytes: int = 256 * 1024 * 1024
    command_timeout_s: int = 90
    task_timeout_s: int = 20 * 60
    output_display_bytes: int = 32 * 1024
    output_kill_bytes: int = 2 * 1024 * 1024
    sandbox_memory_mib: int = 1024
    sandbox_pids: int = 96
    sandbox_nofile: int = 256
    sandbox_cpus: float = 1.0
    sandbox_tmpfs_mib: int = 64
    max_iterations: int = 14
    max_tool_calls: int = 40
    max_model_tokens_total: int = 60000
    context_chars: int = 12000          # conservative: ~3k tokens
    max_gen_tokens: int = 700
    inference_timeout_s: int = 180
    min_free_mem_mib: int = 2500        # admission control for inference (loading a model)
    min_free_mem_resident_mib: int = 800     # floor while the model is already resident in RAM
    request_body_bytes: int = 64 * 1024
    max_file_write_bytes: int = 256 * 1024
    max_changed_files: int = 40


@dataclass(frozen=True)
class Settings:
    data_dir: Path = field(default_factory=lambda: Path(os.environ.get("AGENT_DATA_DIR", "data")).resolve())
    # Sanitized COPIES of repositories, created by the publisher. The API reads these; it never touches an original repository.
    import_dir: Path = field(default_factory=lambda: Path(os.environ.get("AGENT_IMPORT_DIR", "data/imports")).resolve())
    # Typed, authenticated channel to the restricted publisher (the only component allowed to write an original repository).
    publisher_socket: str = os.environ.get("AGENT_PUBLISHER_SOCKET", "")
    publisher_uid: int = int(os.environ.get("AGENT_PUBLISHER_UID", "-1"))
    publisher_key_file: str = os.environ.get("AGENT_PUBLISHER_KEY_FILE", "")
    # Only loopback inference endpoints are accepted (validated in model.py).
    model_endpoint: str = os.environ.get("AGENT_MODEL_ENDPOINT", "http://127.0.0.1:8089")
    model_allowed_hosts: tuple = tuple(h for h in os.environ.get("AGENT_MODEL_ALLOWED_HOSTS", "").split(",") if re.fullmatch(r"[a-z][a-z0-9-]{0,40}", h))
    model_name: str = os.environ.get("AGENT_MODEL_NAME", "qwen2.5-coder-1.5b-instruct-q4_k_m")
    # The API has NO Docker access of any kind. It reaches the sandbox only through the runner's typed RPC socket.
    runner_socket: str = os.environ.get("AGENT_RUNNER_SOCKET", "")
    runner_uid: int = int(os.environ.get("AGENT_RUNNER_UID", "-1"))          # expected owner (worker identity) of the runner socket
    runner_token_file: str = os.environ.get("AGENT_RUNNER_TOKEN_FILE", "")   # shared secret readable only by the API identity
    # Conservative expected memory freed by unloading the model (measured: MemAvailable +788 MiB for a 1.9 GiB RSS model).
    model_evict_gain_mib: int = int(os.environ.get("AGENT_MODEL_EVICT_GAIN_MIB", "700"))
    cookie_secure: bool = os.environ.get("AGENT_COOKIE_SECURE", "1") == "1"
    # DNS-rebinding defence: the Host header must be one of these names (default: this machine only).
    allowed_hosts: tuple = field(default_factory=lambda: tuple(h.strip().lower() for h in os.environ.get("AGENT_ALLOWED_HOSTS", "127.0.0.1,localhost,[::1]").split(",") if h.strip()))
    # There is deliberately no switch that accepts a weak password: every account needs a strong passphrase of its own.
    session_ttl_s: int = _int("AGENT_SESSION_TTL_S", 8 * 3600)
    remote_profile: bool = os.environ.get("AGENT_REMOTE_PROFILE", "") == "1"      # Profile B: OFF unless the operator turns it on; start-up is refused if it is unsafe (mfa.validate_remote)
    planner: bool = field(default_factory=lambda: os.environ.get("INTERLLM_PLANNER", "1") != "0")          # platform-driven per-file plan for plain editing requests
    limits: Limits = field(default_factory=Limits)

    @property
    def db_path(self) -> Path: return self.data_dir / "state.db"
    @property
    def snapshots_dir(self) -> Path: return self.data_dir / "snapshots"
    @property
    def workspaces_dir(self) -> Path: return self.data_dir / "workspaces"

"""Runner configuration. Read from the environment of the runner's own unit; the API never influences it."""
from __future__ import annotations

import hashlib
import json
import os
from dataclasses import asdict, dataclass, field

from .admission import Policy

SYSTEM_SOCKETS = ("/var/run/docker.sock", "/run/docker.sock")
IMAGE_ID_RE = r"^sha256:[0-9a-f]{64}$"


@dataclass(frozen=True)
class Limits:
    memory_mib: int = 1024
    pids: int = 96
    nofile: int = 256
    cpus: float = 1.0
    work_tmpfs_mib: int = 256
    tmp_tmpfs_mib: int = 64
    shm_mib: int = 32
    command_timeout_s: int = 90
    output_display_bytes: int = 32 * 1024
    output_kill_bytes: int = 2 * 1024 * 1024
    uid: int = 65532


@dataclass(frozen=True)
class RunnerConfig:
    docker_socket: str = ""
    docker_bin: str = "/usr/bin/docker"
    docker_config_dir: str = ""                 # private empty dir; keeps contexts/config.json out
    expected_data_root: str = "/var/lib/interllm-worker/docker"
    required_runtime: str = "runsc"
    runsc_path: str = "/opt/interllm/bin/runsc"
    image_id: str = ""                          # sha256:<image id>, never a mutable tag
    attestation_path: str = "/etc/interllm-worker/attestation.json"
    attestation_max_age_days: int = 30
    attestation_owner_uid: int = 0              # root; tests override
    forbidden_daemon_ids: tuple[str, ...] = ()  # e.g. the system daemon's ID from the baseline
    ipc_path: str = "/run/interllm-ipc/runner.sock"
    ipc_gid: int = -1                           # group allowed on the socket (contains ONLY the API identity)
    api_uid: int = -1                           # the one UID allowed to connect
    token_path: str = "/etc/interllm-worker/ipc.token"
    cgroup_driver: str = "systemd"             # Docker: rootless resource limits need cgroup v2 AND the systemd driver (user manager)
    service_cgroup: str = ""                    # cgroup dir of the worker service (for measurement)
    lock_path: str = ""                         # exclusive per-worker lock (default: next to the private docker socket)
    spool_dir: str = "/var/lib/interllm-worker/spool"   # bounded scratch for the workspace tar (never in memory as a whole)
    daemon_config_path: str = "/etc/interllm-worker/daemon.json"
    approved_runtime_args: tuple[str, ...] = ("--platform=systrap", "--network=none", "--systemd-cgroup")
    max_connections: int = 4
    handshake_deadline_s: float = 10.0
    request_deadline_s: float = 150.0
    status_min_interval_s: float = 1.0
    status_cache_s: float = 10.0
    cleanup_retries: int = 3
    monitor_fail_limit: int = 3
    policy: Policy = field(default_factory=Policy)
    limits: Limits = field(default_factory=Limits)

    def validate(self) -> list[str]:
        """Problems with the configuration itself (identities, paths). Empty list == acceptable."""
        bad = []
        if self.api_uid <= 0: bad.append("api_uid must be a positive explicit UID")
        if self.ipc_gid <= 0: bad.append("ipc_gid must be a positive explicit GID")
        if not os.path.isabs(self.docker_socket or ""): bad.append("docker_socket must be an absolute path")
        for n in ("ipc_path", "spool_dir", "attestation_path", "token_path", "runsc_path", "daemon_config_path"):
            if not os.path.isabs(getattr(self, n)): bad.append(f"{n} must be absolute")
        if not os.path.isabs(self.effective_lock_path()): bad.append("lock_path must be absolute")
        if self.attestation_max_age_days < 1 or self.attestation_max_age_days > 90: bad.append("attestation_max_age_days out of range")
        if not 1 <= self.max_connections <= 16: bad.append("max_connections out of range")
        if self.limits.memory_mib < 64 or self.limits.pids < 8 or not 0.1 <= self.limits.cpus <= 4: bad.append("limits out of range")
        if self.cgroup_driver != "systemd": bad.append("Docker documents resource limits for rootless mode only with cgroup v2 AND the systemd driver")
        if "--ignore-cgroups" in self.approved_runtime_args or "--rootless=true" in self.approved_runtime_args or "--rootless" in self.approved_runtime_args:
            bad.append("approved_runtime_args contains a flag that disables cgroup enforcement or uses built-in rootless mode")
        return bad

    def effective_lock_path(self) -> str: return self.lock_path or os.path.join(os.path.dirname(self.docker_socket or "/nonexistent"), "interllm-runner.lock")

    def policy_hash(self) -> str:
        return hashlib.sha256(json.dumps({"p": asdict(self.policy), "l": asdict(self.limits), "rt": self.required_runtime,
                                          "args": list(self.approved_runtime_args), "ep": self.docker_socket, "cgd": self.cgroup_driver},
                                         sort_keys=True).encode()).hexdigest()


def from_env(env=os.environ) -> RunnerConfig:
    g = lambda k, d="": env.get(k, d)
    return RunnerConfig(
        docker_socket=g("RUNNER_DOCKER_SOCKET"), docker_config_dir=g("RUNNER_DOCKER_CONFIG"),
        image_id=g("RUNNER_IMAGE_ID"), ipc_path=g("RUNNER_IPC_PATH", "/run/interllm-ipc/runner.sock"),
        ipc_gid=int(g("RUNNER_IPC_GID", "-1")), api_uid=int(g("RUNNER_API_UID", "-1")),
        cgroup_driver=g("RUNNER_CGROUP_DRIVER") or "systemd",
        lock_path=g("RUNNER_LOCK_PATH"), spool_dir=g("RUNNER_SPOOL_DIR", "/var/lib/interllm-worker/spool"),
        service_cgroup=g("RUNNER_SERVICE_CGROUP"), daemon_config_path=g("RUNNER_DAEMON_CONFIG", "/etc/interllm-worker/daemon.json"),
        forbidden_daemon_ids=tuple(x for x in g("RUNNER_FORBIDDEN_DAEMON_IDS").split(",") if x))

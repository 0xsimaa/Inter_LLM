"""Offline validation of the locked Phase 2B examples, never a launch authorizer."""

import configparser
import json
import os
import re
import stat
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CONFIG = ROOT / "config/phase-2b"
MARKER = "TEMPLATE — NOT INSTALLED OR ACTIVATED"
WORKER = "interllm-worker"
STATE = "/var/lib/interllm-worker"
RUN = "/run/user/@WORKER_UID@/interllm"
ENDPOINT = f"unix://{RUN}/docker.sock"
DAEMON = "daemon.json.example"
SERVICE = "worker.service.example"
ENV = "worker.env.example"
POLICY = "runtime-policy.example"
LIMITS = "resource-limits.example"
DIRS = "directories.example"
FILES = {DAEMON, SERVICE, ENV, POLICY, LIMITS, DIRS}


def require(ok, problem):
    if not ok:
        raise ValueError(problem)


def check_fields(actual, expected, field):
    """A closed profile rejects unknown options and JSON boolean/integer confusion."""
    require(type(actual) is type(expected), f"{field}: wrong type")
    if isinstance(expected, dict):
        require(actual.keys() == expected.keys(), f"{field}: missing or extra keys")
        for key, value in expected.items():
            check_fields(actual[key], value, f"{field}.{key}")
    elif isinstance(expected, list):
        require(len(actual) == len(expected), f"{field}: wrong list size")
        for item, value in zip(actual, expected):
            check_fields(item, value, field)
    else:
        require(actual == expected, f"{field}: outside the approved profile")


def read_file(root, relative, size_limit=65536):
    """Read a local regular file without following links. Only for static review."""
    parts = relative.split("/")
    require(all(re.fullmatch(r"[A-Za-z0-9_.-]+", p) and p not in (".", "..")
                for p in parts), "unsafe relative path")
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    directory = os.open(root, flags | os.O_DIRECTORY)
    try:
        for part in parts[:-1]:
            child = os.open(part, flags | os.O_DIRECTORY, dir_fd=directory)
            os.close(directory)
            directory = child
        with os.fdopen(os.open(parts[-1], flags, dir_fd=directory), "rb") as stream:
            metadata = os.fstat(stream.fileno())
            require(stat.S_ISREG(metadata.st_mode) and metadata.st_nlink == 1,
                    "expected a single-link regular file")
            data = stream.read(size_limit + 1)
            require(len(data) <= size_limit, "file too large")
            return data.decode("utf-8")
    finally:
        os.close(directory)


def unique_object(pairs):
    obj = {}
    for key, value in pairs:
        require(key not in obj, "duplicate JSON key")
        obj[key] = value
    return obj


def parse(name, content):
    require(MARKER in content and "\x00" not in content, "invalid template label or bytes")
    if name not in (ENV, SERVICE):
        return json.loads(content, object_pairs_hook=unique_object)
    require(content.splitlines()[0] == "# " + MARKER, "invalid header")
    if name == ENV:
        pairs = []
        for line in content.splitlines()[1:]:
            if line and not line.startswith("#"):
                require(re.fullmatch(r"[A-Z_]+=[a-z]+", line), "invalid environment syntax")
                pairs.append(line.split("=", 1))
        return unique_object(pairs)
    unit = configparser.ConfigParser(interpolation=None, delimiters=("=",), strict=True)
    unit.optionxform = str
    require(all(not line.startswith((" ", "\t")) and not line.endswith("\\")
                for line in content.splitlines()), "unexpected unit continuation")
    unit.read_string(content)
    require(not unit.defaults(), "unit defaults forbidden")
    return {section: dict(unit[section]) for section in unit.sections()}


def engine_profile():
    return {
        "labels": [f"io.interllm.stage={MARKER}"], "hosts": [ENDPOINT], "rootless": True,
        "group": "0", "data-root": STATE + "/docker", "exec-root": RUN + "/exec",
        "pidfile": RUN + "/engine.pid", "exec-opts": ["native.cgroupdriver=systemd"],
        "default-runtime": "runsc",
        "runtimes": {"runsc": {
            "path": "/opt/interllm/bin/runsc",
            "runtimeArgs": ["--platform=systrap", "--network=none", "--rootless=true"],
        }},
        "bridge": "none", "iptables": False, "ip6tables": False, "ip-forward": False,
        "ip-masq": False, "userland-proxy": False, "no-new-privileges": True,
        "live-restore": False, "log-driver": "none",
    }


def runtime_profile():
    return {
        "status": MARKER, "worker": WORKER, "endpoint": ENDPOINT,
        "dispatch_enabled": False, "require_rootless": True, "runtime": "runsc",
        "platform": "systrap", "fallback": None, "require_seccomp": True,
        "require_mandatory_access_control": True, "allow_remote_fetch": False,
        "allow_system_daemon": False,
        "job": {
            "user": "10001:10001", "privileged": False, "read_only_root": True,
            "cap_drop": ["ALL"], "cap_add": [], "no_new_privileges": True,
            "network": "none", "pid": "private", "ipc": "private", "uts": "private",
            "cgroupns": "private", "userns": "daemon-rootless",
            "host_mounts": [], "devices": [], "published_ports": [],
            "writable_tmpfs": ["/work", "/tmp", "/dev/shm"],
        },
    }


def limit_profile():
    return {
        "status": MARKER, "active_tasks": 1, "queued_total": 4, "queued_per_user": 1,
        "job": {
            "cpu_millicores": 1000, "memory_mib": 1024, "swap_mib": 0,
            "pids": 96, "nofile": 256, "workspace_mib": 256, "temp_mib": 64,
            "shm_mib": 32,
        },
        "task": {
            "snapshot_mib": 64, "source_entries": 10000, "single_file_mib": 2,
            "persistent_mib": 512, "command_seconds": 90, "total_seconds": 1200,
            "display_bytes": 32 * 1024, "terminate_bytes": 2 * 1024 * 1024,
        },
        "admission": {
            "mode": "sequential", "host_reserve_mib": 2048,
            "control_mib": 768, "runtime_mib": 512, "model_mib": 2048,
        },
    }


def directory_profile():
    entries = {
        "/etc/interllm-worker": ["root", WORKER, "0750"],
        STATE: ["root", WORKER, "0750"],
        RUN: [WORKER, WORKER, "0700"],
    }
    for child in ("home", "home/.config/docker", "docker", "tasks", "quarantine"):
        entries[f"{STATE}/{child}"] = [WORKER, WORKER, "0700"]
    for child in ("audit", "artifacts"):
        entries[f"/var/lib/interllm-api/{child}"] = ["interllm-api", "interllm-api", "0700"]
    return {"status": MARKER, "directories": entries}


def unit_profile():
    return {
        "Unit": {
            "Description": "InterLLM isolated worker engine",
            "ConditionUser": WORKER,
            "ConditionPathExists": "/etc/interllm-worker/daemon.json",
        },
        "Service": {
            "Type": "simple", "ExecCondition": "/usr/bin/false",
            "EnvironmentFile": "/etc/interllm-worker/worker.env",
            "RuntimeDirectory": "interllm", "RuntimeDirectoryMode": "0700",
            "UMask": "0077", "Delegate": "cpu memory pids", "CPUQuota": "150%",
            "MemoryMax": "1536M", "MemorySwapMax": "0", "TasksMax": "288",
            "ExecStart": (
                "/usr/bin/env -i HOME=%h USER=%u LOGNAME=%u PATH=/usr/bin "
                "XDG_RUNTIME_DIR=%t DBUS_SESSION_BUS_ADDRESS=unix:path=%t/bus "
                "DOCKERD_ROOTLESS_ROOTLESSKIT_NET=${DOCKERD_ROOTLESS_ROOTLESSKIT_NET} "
                "DOCKERD_ROOTLESS_ROOTLESSKIT_PORT_DRIVER=${DOCKERD_ROOTLESS_ROOTLESSKIT_PORT_DRIVER} "
                "/usr/bin/dockerd-rootless.sh --config-file=/etc/interllm-worker/daemon.json"
            ),
            "Restart": "no", "KillMode": "control-group", "TimeoutStopSec": "20",
        },
    }


def load_templates():
    require({p.name for p in CONFIG.iterdir()} == FILES, "unexpected template inventory")
    return {name: parse(name, read_file(ROOT, "config/phase-2b/" + name)) for name in FILES}


def validate(templates):
    check_fields(templates, {
        DAEMON: engine_profile(),
        ENV: {
            "DOCKERD_ROOTLESS_ROOTLESSKIT_NET": "none",
            "DOCKERD_ROOTLESS_ROOTLESSKIT_PORT_DRIVER": "none",
        },
        SERVICE: unit_profile(),
        POLICY: runtime_profile(),
        LIMITS: limit_profile(),
        DIRS: directory_profile(),
    }, "templates")


if __name__ == "__main__":
    try:
        validate(load_templates())
    except (ValueError, OSError, configparser.Error, RecursionError) as error:
        raise SystemExit(f"Rejected template set: {error}") from error
    print("6 closed template schemas passed. Dispatch disabled. Runtime unverified.")

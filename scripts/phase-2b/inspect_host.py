"""Read local worker prerequisites. No daemon calls, NSS queries or host writes."""

import argparse
import json
import os
import re
import shutil
from pathlib import Path

WORKER = "interllm-worker"
COUNT = 65536
PORTS = {8000, 8080, 8443}  # Proposed pilot ports only.
MAX_ID = 2**32 - 2  # Linux reserves the all-ones value.


def interval(start, count):
    if type(start) is not int or type(count) is not int:
        raise ValueError("expected integer ID boundaries")
    if start < 1 or count < 1 or start + count - 1 > MAX_ID:
        raise ValueError("invalid ID interval")
    return start, start + count - 1


def read_allocations(lines):
    records = []
    for line in lines:
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        owner, start, count = line.split(":")
        if not owner or not start.isdecimal() or not count.isdecimal():
            raise ValueError("malformed subordinate ID entry")
        low, high = interval(int(start), int(count))
        records.append((low, high, owner))
    records.sort()
    for first, second in zip(records, records[1:]):
        if first[1] >= second[0]:
            raise ValueError("existing subordinate allocations overlap")
    return records


def check_candidate(start, records, real_ids, minimum, maximum):
    """Reject an overlap, even of one ID. Never reserve or suggest an ID."""
    low, high = interval(start, COUNT)
    if low < minimum or high > maximum:
        raise ValueError("outside local allocation policy")
    if any(low <= end and begin <= high for begin, end, _ in records):
        raise ValueError("subordinate ID conflict")
    if any(low <= number <= high for number in real_ids):
        raise ValueError("ordinary account or group ID conflict")


def inspect_ids(kind, proposed):
    source = "passwd" if kind == "UID" else "group"
    lines = Path("/etc", source).read_text().splitlines()
    identities = {}
    for line in lines:
        if not line or line.startswith("#"):
            continue
        fields = line.split(":")
        if len(fields) < 3 or not fields[0] or fields[0] in identities:
            raise ValueError("ambiguous identity record")
        identities[fields[0]] = int(fields[2])
    records = read_allocations(Path("/etc/sub" + kind.lower()).read_text().splitlines())
    limits = dict(re.findall(r"(?m)^(SUB_[A-Z_]+)\s+(\d+)", Path("/etc/login.defs").read_text()))
    report = {
        "worker_in_local_file": WORKER in identities,
        "worker_range_count": sum(
            owner in {WORKER, str(identities.get(WORKER, -1))} for _, _, owner in records
        ),
        "occupied_blocks": len(records),
        "default_count": int(limits[f"SUB_{kind}_COUNT"]),
    }
    if proposed is not None:
        if report["worker_in_local_file"] or report["worker_range_count"]:
            raise ValueError("worker identity or allocation already exists")
        check_candidate(
            proposed, records, identities.values(),
            int(limits[f"SUB_{kind}_MIN"]), int(limits[f"SUB_{kind}_MAX"]),
        )
        report["candidate"] = "clear in local files only"
    return report


def mapped_count(kind):
    lines = Path(f"/proc/self/{kind}_map").read_text().splitlines()
    return sum(int(row.split()[2]) for row in lines)


def listener_summary():
    result = {}
    for family in ("tcp", "tcp6"):
        try:
            lines = Path("/proc/net", family).read_text().splitlines()[1:]
        except OSError:
            result[family] = "unknown"
            continue
        ports = {int(row.split()[1].split(":")[-1], 16)
                 for row in lines if row.split()[3] == "0A"}
        result[family] = sorted(PORTS & ports)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--uid-start", type=int, help="hypothetical subordinate UID start")
    parser.add_argument("--gid-start", type=int, help="hypothetical subordinate GID start")
    args = parser.parse_args()
    if (args.uid_start is None) != (args.gid_start is None):
        parser.error("supply both candidate starts or neither")
    uid = os.getuid()
    manager = Path(f"/sys/fs/cgroup/user.slice/user-{uid}.slice/user@{uid}.service")
    flags = ("NoNewPrivs", "Seccomp", "CapBnd")
    report = {
        "scope": "Visible namespace and local files only. Empty results do not prove availability.",
        "pid1": Path("/proc/1/comm").read_text().strip(),
        "mapped_uids": mapped_count("uid"),
        "mapped_gids": mapped_count("gid"),
        "flags": [line for line in Path("/proc/self/status").read_text().splitlines()
                  if line.startswith(flags)],
        "subuids": inspect_ids("UID", args.uid_start),
        "subgids": inspect_ids("GID", args.gid_start),
        "user_manager": {
            key: (manager / key).read_text().split() if (manager / key).is_file() else None
            for key in ("cgroup.controllers", "cgroup.subtree_control")
        },
        "visible_tcp_listeners": listener_summary(),
        "worker_path_exists": os.path.lexists("/var/lib/interllm-worker"),
        "visible_executables": {
            key: bool(shutil.which(key)) for key in
            ("rootlesskit", "dockerd-rootless.sh", "runsc", "newuidmap", "newgidmap")
        },
        "memory_kib": {
            row.split(":")[0]: int(row.split()[1])
            for row in Path("/proc/meminfo").read_text().splitlines()
            if row.startswith(("MemTotal:", "MemAvailable:", "SwapTotal:"))
        },
    }
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError) as problem:
        raise SystemExit(f"Inventory incomplete: {problem}") from problem

"""Deferred host evidence checks. Removing a decorator requires independent review.

These tests read operator-collected evidence only. They cannot start a daemon or a job.
The operator must establish evidence authenticity and freshness separately.
"""

import json
import unittest
from pathlib import Path


class HostAcceptance(unittest.TestCase):
    @unittest.skip("Phase 2C requires approved identity, daemon and cgroup observations")
    def test_host_identity(self):
        data = json.loads(Path("/run/interllm-review/engine.json").read_text())
        self.assertEqual(data["owner"], "interllm-worker")
        self.assertIs(data["rootless"], True)
        self.assertIs(data["system_socket_access"], False)
        self.assertEqual(data["driver"], "systemd")
        self.assertTrue({"cpu", "memory", "pids"}.issubset(data["delegated"]))

    @unittest.skip("Phase 2D requires an authorized gVisor fixture and enforcement records")
    def test_job_evidence(self):
        data = json.loads(Path("/run/interllm-review/job.json").read_text())
        self.assertEqual(data["runtime"], "runsc")
        self.assertEqual(data["platform"], "systrap")
        self.assertEqual(data["network"], "none")
        self.assertEqual(data["host_mounts"], [])
        for fact in ("memory", "swap", "pids", "cpu", "disk", "seccomp", "mac", "cleanup"):
            self.assertIs(data["enforced"][fact], True)

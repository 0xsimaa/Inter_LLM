"""Exercise the offline schemas with in-memory copies of the release examples."""

import configparser
import copy
import io
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts/phase-2b"))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts/security"))

import audit_release
import validate as policy
import verify_sources
from check_tree import check_file
from inspect_host import check_candidate, read_allocations


class TemplateTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.templates = policy.load_templates()

    def reject(self, name, field, replacement):
        templates = copy.deepcopy(self.templates)
        keys = field.split(".")
        parent = templates[name]
        for key in keys[:-1]:
            parent = parent[key]
        parent[keys[-1]] = replacement
        with self.assertRaises(ValueError):
            policy.validate(templates)

    def test_examples(self):
        policy.validate(self.templates)

    def test_strict_types_and_unknown_options(self):
        self.reject(policy.LIMITS, "active_tasks", True)
        self.reject(policy.POLICY, "dispatch_enabled", 0)
        self.reject(policy.POLICY, "job.network", None)
        self.reject(policy.DAEMON, "insecure-registries", [])
        self.reject(policy.LIMITS, "job.memory_mib", 1024.0)

    def test_missing_and_duplicate_fields(self):
        templates = copy.deepcopy(self.templates)
        del templates[policy.POLICY]["fallback"]
        with self.assertRaises(ValueError):
            policy.validate(templates)
        with self.assertRaises(ValueError):
            policy.parse(policy.POLICY, '{"status":"' + policy.MARKER + '","a":1,"a":2}')
        with self.assertRaises(configparser.Error):
            policy.parse(policy.SERVICE, "# " + policy.MARKER + "\n[Unit]\nKey=a\nKey=b")

    def test_endpoint_separation(self):
        for endpoint in ("unix:///run/docker.sock", "unix:///var/run/docker.sock",
                         "tcp://127.0.0.1:2375", "unix:///run/user/1234/docker.sock"):
            with self.subTest(endpoint=endpoint):
                self.reject(policy.DAEMON, "hosts", [endpoint])
                self.reject(policy.POLICY, "endpoint", endpoint)
        self.reject(policy.DAEMON, "data-root", "/var/lib/docker")
        self.reject(policy.DAEMON, "rootless", False)

    def test_no_admission_or_runtime_fallback(self):
        self.reject(policy.POLICY, "dispatch_enabled", True)
        self.reject(policy.POLICY, "fallback", "runc")
        self.reject(policy.POLICY, "runtime", "runc")
        self.reject(policy.DAEMON, "default-runtime", "runc")
        self.reject(policy.DAEMON, "runtimes", {})
        self.reject(policy.DAEMON, "runtimes.runsc.path", "/usr/bin/true")
        self.reject(policy.SERVICE, "Service.ExecCondition", "/usr/bin/true")
        self.reject(policy.SERVICE, "Service.ExecStart", "/usr/bin/dockerd")
        self.reject(policy.POLICY, "require_seccomp", False)
        self.reject(policy.POLICY, "require_mandatory_access_control", False)

    def test_no_mounts_or_engine_socket(self):
        for source in ("/", "/etc", "/dev", "/run/docker.sock", policy.ENDPOINT):
            with self.subTest(source=source):
                self.reject(policy.POLICY, "job.host_mounts", [source])
        self.reject(policy.POLICY, "job.writable_tmpfs", ["/etc"])
        self.reject(policy.POLICY, "job.devices", ["/dev/kvm"])

    def test_job_identity_and_namespaces(self):
        for field in ("pid", "ipc", "uts", "cgroupns", "userns", "network"):
            with self.subTest(field=field):
                self.reject(policy.POLICY, "job." + field, "host")
        self.reject(policy.POLICY, "job.user", "0:0")
        self.reject(policy.POLICY, "job.privileged", True)
        self.reject(policy.POLICY, "job.cap_add", ["ALL"])
        self.reject(policy.POLICY, "job.read_only_root", False)
        self.reject(policy.POLICY, "job.no_new_privileges", False)

    def test_offline_network(self):
        self.reject(policy.DAEMON, "bridge", "docker0")
        self.reject(policy.DAEMON, "runtimes.runsc.runtimeArgs", ["--network=host"])
        self.reject(policy.POLICY, "job.published_ports", [8443])
        self.reject(policy.POLICY, "allow_remote_fetch", True)
        self.reject(policy.ENV, "DOCKERD_ROOTLESS_ROOTLESSKIT_NET", "host")
        self.reject(policy.ENV, "DOCKER_HOST", policy.ENDPOINT)

    def test_environment_is_literal(self):
        for raw in ("A=one\nA=two", "A=$SHELL", "A=two words", "LD_PRELOAD=/tmp/x"):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                policy.parse(policy.ENV, "# " + policy.MARKER + "\n" + raw)

    def test_modes_and_ownership(self):
        for value in (["root", "docker", "0770"], ["operator", "operator", "0700"],
                      [policy.WORKER, policy.WORKER, "0755"]):
            self.reject(policy.DIRS, "directories." + policy.RUN, value)
        self.reject(policy.SERVICE, "Service.UMask", "0022")

    def test_quotas(self):
        for group in ("job", "task", "admission"):
            for field, value in self.templates[policy.LIMITS][group].items():
                with self.subTest(field=field):
                    new_value = value + 1 if isinstance(value, int) else "parallel"
                    self.reject(policy.LIMITS, f"{group}.{field}", new_value)
        self.reject(policy.LIMITS, "active_tasks", 2)
        self.reject(policy.SERVICE, "Service.MemorySwapMax", "infinity")

    def test_credential_detector(self):
        for sample in ("API_KEY=" + "x" * 20, "-----BEGIN " + "PRIVATE KEY-----",
                       "https://user:" + "example" + "@localhost/"):
            with self.assertRaises(ValueError):
                check_file("example", sample + "\n")


class MappingTests(unittest.TestCase):
    def setUp(self):
        self.existing = read_allocations(["demo:300000:65536", "other:365536:65536"])

    def test_ranges_including_edges(self):
        for start in (300000, 365535, 365536, 431071):
            with self.subTest(start=start), self.assertRaisesRegex(ValueError, "conflict"):
                check_candidate(start, self.existing, {1000}, 100000, 900000)

    def test_independent_synthetic_ranges(self):
        check_candidate(500000, self.existing, {1000}, 100000, 900000)
        with self.assertRaisesRegex(ValueError, "ordinary"):
            check_candidate(500000, self.existing, {500005}, 100000, 900000)

    def test_fail_closed_on_invalid_records(self):
        for records in (["a:2:3", "b:4:2"], ["broken"], ["a:3:0"], ["a:4294967294:2"]):
            with self.subTest(records=records), self.assertRaises(ValueError):
                read_allocations(records)
        with self.assertRaises(ValueError):
            check_candidate(900000, self.existing, set(), 100000, 900000)


class ReleaseTests(unittest.TestCase):
    def test_scan_reports_categories_without_values(self):
        for line, expected in [
            ("SESSION_SECRET=" + "X" * 30, "secret assignment"),
            ("ssh" + "://person:" + "example" + "@localhost", "URI credentials"),
            ("ASI" + "A" + "A" * 16, "cloud key"),
            ("gh" + "p_" + "x" * 25, "provider token"),
            ("-----BEGIN OPENSSH " + "PRIVATE KEY-----", "private key"),
            ("contact" + "@example.org", "email address"),
        ]:
            with self.subTest(category=expected):
                findings = set()
                audit_release.inspect_text(line.encode(), "fixture", findings)
                self.assertIn(("fixture", 1, expected), findings)
                self.assertNotIn(line, repr(findings))

    def test_opaque_data_is_flagged(self):
        findings = set()
        audit_release.inspect_text(bytes([0, 255]), "fixture", findings)
        self.assertTrue(findings)

    def test_archive_path_confined(self):
        package = SimpleNamespace(filename="../other.pkg.tar.zst")
        with self.assertRaisesRegex(ValueError, "filename"):
            verify_sources.verify_package(package, None)

    def test_hash_mismatch_prevents_verification(self):
        package = SimpleNamespace(filename="fixture.pkg.tar.zst", sha256sum="0" * 64)
        with (
            patch("os.path.lexists", return_value=True),
            patch.object(verify_sources, "open_regular", return_value=io.BytesIO(b"fixture")),
            self.assertRaisesRegex(ValueError, "hash mismatch"),
        ):
            verify_sources.verify_package(package, None)

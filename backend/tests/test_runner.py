import base64, json, os, platform, socket, threading, time, tracemalloc
from pathlib import Path
import pytest
from runner import admission as A
from runner.attestation import GATES, SCHEMA
from runner.config import RunnerConfig
from runner.contract import decoded_len
from runner.executor import Executor, build_tar, helper_manifest, sha256_file
from runner.qualify import Qualifier
from runner.spawn import clean_env
from runner.workspace import Spool
from app.safefs import PathError
from tests.fakes import FakeCgroups, FakeDocker, GOOD_INFO, IMAGE, tar_names

MEASURED = {"engine_idle_mib": 420, "job_overhead_mib": 280, "job_peak_mib": 800, "runner_rss_mib": 40}


def mk(tmp, **kw):
    """Fully valid runner environment built from tmp files; individual tests break one thing at a time."""
    sock = tmp / "w.sock"
    s = socket.socket(socket.AF_UNIX); s.bind(str(sock)); os.chmod(sock, 0o600); s.listen(1)
    bindir = tmp / "bin"; (bindir / "gvisor-bin").mkdir(parents=True)
    (bindir / "runsc").write_bytes(b"fake-runsc"); (bindir / "gvisor-bin" / "gvisor_sentry").write_bytes(b"fake-sentry")
    (tmp / "daemon.json").write_text('{"default-runtime": "runsc"}'); (tmp / "spool").mkdir(mode=0o700, exist_ok=True)
    cfg = RunnerConfig(docker_socket=str(sock), docker_config_dir=str(tmp), image_id=IMAGE, runsc_path=str(bindir / "runsc"),
                       attestation_path=str(tmp / "att.json"), attestation_owner_uid=os.getuid(), api_uid=os.getuid(),
                       daemon_config_path=str(tmp / "daemon.json"), spool_dir=str(tmp / "spool"),
                       ipc_gid=os.getgid(), ipc_path=str(tmp / "ipc" / "runner.sock"), token_path=str(tmp / "tok"), **kw)
    return cfg, s


def attest(cfg, **over):
    ev = {g: {"passed": True, "facts": {"ok": True}} for g in GATES}
    a = {"schema_version": SCHEMA, "created": time.time(), "qualification_id": "0123456789abcdef", "daemon_id": GOOD_INFO["ID"], "daemon_endpoint": cfg.docker_socket,
         "runtime_path": cfg.runsc_path, "runtime_args": list(cfg.approved_runtime_args), "runtime_manifest": helper_manifest(cfg.runsc_path),
         "daemon_config_sha256": sha256_file(cfg.daemon_config_path), "image_id": cfg.image_id, "kernel": platform.release(), "policy_hash": cfg.policy_hash(),
         "evidence": ev, "templates": ["python_unittest", "python_compile", "python_build"], "measured": dict(MEASURED), "notes": []}
    a.update(over); Path(cfg.attestation_path).write_text(json.dumps(a)); os.chmod(cfg.attestation_path, 0o644); return a


def ex_for(cfg, fake, avail=8000, total=15761, psi=(0.0, 0.0), reconciled=True, **kw):
    e = Executor(cfg, fake, meminfo=lambda: (avail, total), psi=lambda: psi, watchdog_interval=0.01, **kw)
    e.reconciled = reconciled
    return e


def fd_for(cfg): return FakeDocker(runsc=cfg.runsc_path)
def files(**kw): return [{"path": p.replace("__", "/"), "mode": 0o644, "data": base64.b64encode(c).decode()} for p, c in (kw or {"test_a.py": b"x=1\n"}).items()]
def info_calls(fake): return sum(1 for c in fake.calls if c[3] == "info")


# ------------------------------------------------------------------ admission (pure)
def test_admission_thresholds_from_measurements():
    m = A.Measured.parse(MEASURED); p = A.Policy()
    assert A.reserve_mib(15761, p) == 2048
    assert A.required_available_mib(m, 15761, p) == 1024 + int(280 * 1.25) + 2048 == 3422
    assert A.decide(mem_available_mib=3422, mem_total_mib=15761, psi_some_avg10=0, measured=m).action == "ADMIT"
    d = A.decide(mem_available_mib=3000, mem_total_mib=15761, psi_some_avg10=0, measured=m); assert (d.action, d.shortfall_mib) == ("DEFER", 422)
    assert A.decide(mem_available_mib=9000, mem_total_mib=15761, psi_some_avg10=12.0, measured=m).action == "DEFER"
    assert A.decide(mem_available_mib=9000, mem_total_mib=15761, psi_some_avg10=0, measured=None).action == "BLOCKED"
    for bad in ({"engine_idle_mib": 0, "job_overhead_mib": 1, "job_peak_mib": 1, "runner_rss_mib": 1}, {"engine_idle_mib": -1, "job_overhead_mib": 1, "job_peak_mib": 1, "runner_rss_mib": 1}, {}, None, "x"):
        assert A.Measured.parse(bad) is None
    assert A.reserve_mib(64000, p) == 8000
    assert A.abort_reason(mem_available_mib=900, mem_total_mib=15761, psi_full_avg10=0) is not None
    assert A.abort_reason(mem_available_mib=5000, mem_total_mib=15761, psi_full_avg10=6.0) is not None
    assert A.abort_reason(mem_available_mib=5000, mem_total_mib=15761, psi_full_avg10=0.1) is None


def test_eviction_rule():
    d = A.Decision("DEFER", 422, "")
    assert A.should_evict_model(d, True, 700) and not A.should_evict_model(d, True, 300) and not A.should_evict_model(d, False, 700)
    assert not A.should_evict_model(A.Decision("ADMIT"), True, 700) and not A.should_evict_model(A.Decision("BLOCKED"), True, 700)


# ------------------------------------------------------------------ configuration validation
@pytest.mark.parametrize("over,frag", [({"api_uid": 0}, "api_uid"), ({"ipc_gid": -1}, "ipc_gid"), ({"docker_socket": "rel.sock"}, "absolute"),
                                       ({"cgroup_driver": "cgroupfs"}, "systemd driver"), ({"approved_runtime_args": ("--platform=systrap", "--ignore-cgroups")}, "disables cgroup"),
                                       ({"approved_runtime_args": ("--rootless=true",)}, "rootless"), ({"max_connections": 0}, "max_connections")])
def test_config_validate_rejects(tmp_path, over, frag):
    cfg, s = mk(tmp_path); bad = RunnerConfig(**{**cfg.__dict__, **over})
    assert any(frag in p for p in bad.validate()), bad.validate()
    assert not ex_for(bad, fd_for(bad)).verify()["ok"]


def test_config_valid_baseline(tmp_path):
    cfg, s = mk(tmp_path); assert cfg.validate() == []


# ------------------------------------------------------------------ verify fails closed
def test_verify_happy_path(tmp_path):
    cfg, s = mk(tmp_path); attest(cfg); v = ex_for(cfg, fd_for(cfg)).verify()
    assert v["ok"] and v["qualified"] and v["templates"] == ["python_unittest", "python_compile", "python_build"] and v["measured"]["job_overhead_mib"] == 280


@pytest.mark.parametrize("what", ["no_socket", "system_socket", "foreign_owner", "world_mode", "not_a_socket", "root_runner", "not_rootless", "no_runsc", "default_runc", "bad_root",
                                  "tag_image", "image_mismatch", "forbidden_id", "daemon_down", "cgroup_v1", "cgroupfs_driver", "runtime_path", "runtime_args_changed", "ignore_cgroups_arg"])
def test_verify_fails_closed(tmp_path, what):
    cfg, s = mk(tmp_path); fake = fd_for(cfg); kw = {}
    if what == "no_socket": cfg = RunnerConfig(**{**cfg.__dict__, "docker_socket": ""})
    if what == "system_socket": cfg = RunnerConfig(**{**cfg.__dict__, "docker_socket": "/run/docker.sock"})
    if what == "foreign_owner": kw["euid"] = lambda: os.getuid() + 1
    if what == "world_mode": os.chmod(cfg.docker_socket, 0o666)
    if what == "not_a_socket": os.unlink(cfg.docker_socket); Path(cfg.docker_socket).write_text("x")
    if what == "root_runner": kw["euid"] = lambda: 0
    if what == "not_rootless": fake.info["SecurityOptions"] = ["name=seccomp"]
    if what == "no_runsc": fake.info["Runtimes"] = {"runc": {}}
    if what == "default_runc": fake.info["DefaultRuntime"] = "runc"
    if what == "bad_root": fake.info["DockerRootDir"] = "/var/lib/docker"
    if what == "tag_image": cfg = RunnerConfig(**{**cfg.__dict__, "image_id": "python:3.14-slim"})
    if what == "image_mismatch": fake.image_id = "sha256:" + "b" * 64
    if what == "forbidden_id": cfg = RunnerConfig(**{**cfg.__dict__, "forbidden_daemon_ids": ("WORKER-DAEMON-ID",)})
    if what == "daemon_down": fake.fail_info = True
    if what == "cgroup_v1": fake.info["CgroupVersion"] = "1"
    if what == "cgroupfs_driver": fake.info["CgroupDriver"] = "cgroupfs"
    if what == "runtime_path": fake.info["Runtimes"]["runsc"]["path"] = "/usr/bin/runsc"
    if what == "runtime_args_changed": fake.info["Runtimes"]["runsc"]["runtimeArgs"] = ["--platform=ptrace", "--network=none", "--systemd-cgroup"]
    if what == "ignore_cgroups_arg": fake.info["Runtimes"]["runsc"]["runtimeArgs"] = ["--platform=systrap", "--network=none", "--ignore-cgroups"]
    attest(cfg)
    v = ex_for(cfg, fake, **kw).verify()
    assert not v["ok"] and not v["qualified"] and v["checks"]
    if what in ("no_socket", "foreign_owner", "world_mode", "not_a_socket", "root_runner", "system_socket"): assert not fake.calls


# ------------------------------------------------------------------ attestation binding and strictness
BIND = ["missing", "not_root", "writable", "daemon_id", "endpoint", "runtime_file_changed", "helper_changed", "helper_added", "runtime_path", "runtime_args", "daemon_config",
        "image", "kernel", "policy", "old", "future", "canary_false", "evidence_missing", "evidence_empty_facts", "no_measured", "zero_measured", "schema_v1", "unknown_field",
        "bad_type_created", "bad_type_measured", "no_templates", "symlink"]


@pytest.mark.parametrize("what", BIND)
def test_attestation_gates(tmp_path, what):
    cfg, s = mk(tmp_path); fake = fd_for(cfg)
    if what != "missing":
        a = attest(cfg)
        if what == "not_root": cfg = RunnerConfig(**{**cfg.__dict__, "attestation_owner_uid": 0})
        if what == "writable": os.chmod(cfg.attestation_path, 0o666)
        if what == "daemon_id": attest(cfg, daemon_id="OTHER")
        if what == "endpoint": attest(cfg, daemon_endpoint="/run/other.sock")
        if what == "runtime_file_changed": Path(cfg.runsc_path).write_bytes(b"tampered")
        if what == "helper_changed": (Path(cfg.runsc_path).parent / "gvisor-bin" / "gvisor_sentry").write_bytes(b"tampered")
        if what == "helper_added": (Path(cfg.runsc_path).parent / "gvisor-bin" / "extra").write_bytes(b"new")
        if what == "runtime_path": attest(cfg, runtime_path="/usr/bin/runsc")
        if what == "runtime_args": attest(cfg, runtime_args=["--platform=ptrace"])
        if what == "daemon_config": Path(cfg.daemon_config_path).write_text('{"default-runtime":"runc"}')
        if what == "image": attest(cfg, image_id="sha256:" + "c" * 64)
        if what == "kernel": attest(cfg, kernel="0.0.1")
        if what == "policy": attest(cfg, policy_hash="0" * 64)
        if what == "old": attest(cfg, created=time.time() - 60 * 86400)
        if what == "future": attest(cfg, created=time.time() + 3600)
        if what == "canary_false": a["evidence"]["memory_enforcement"]["passed"] = False; Path(cfg.attestation_path).write_text(json.dumps(a))
        if what == "evidence_missing": del a["evidence"]["cpu_enforcement"]; Path(cfg.attestation_path).write_text(json.dumps(a))
        if what == "evidence_empty_facts": a["evidence"]["pids_enforcement"]["facts"] = {}; Path(cfg.attestation_path).write_text(json.dumps(a))
        if what == "no_measured": attest(cfg, measured={})
        if what == "zero_measured": attest(cfg, measured={**MEASURED, "job_overhead_mib": 0})
        if what == "schema_v1": attest(cfg, schema_version=1)
        if what == "unknown_field": attest(cfg, surprise=1)
        if what == "bad_type_created": attest(cfg, created="yesterday")
        if what == "bad_type_measured": attest(cfg, measured={**MEASURED, "job_overhead_mib": "280"})
        if what == "no_templates": attest(cfg, templates=[])
        if what == "symlink":
            real = tmp_path / "real.json"; os.replace(cfg.attestation_path, real); os.symlink(real, cfg.attestation_path)
    v = ex_for(cfg, fake).verify()
    assert not v["qualified"], what
    assert not any(c["name"] in ("socket_is_socket", "daemon_reachable") and not c["ok"] for c in v["checks"])


# ------------------------------------------------------------------ fresh verification before EVERY job (no 30 s cache)
def test_every_job_is_freshly_verified(tmp_path):
    cfg, s = mk(tmp_path); attest(cfg); fake = fd_for(cfg); ex = ex_for(cfg, fake)
    ex.run("python_unittest", None, files(), 30); n1 = info_calls(fake)
    ex.run("python_unittest", None, files(), 30); n2 = info_calls(fake)
    assert n1 >= 2 and n2 - n1 >= 2                           # early admission + pre-launch verification, per job, no caching
    ex.verify(); ex.verify(); assert info_calls(fake) - n2 == 2
    c0 = info_calls(fake); ex.status_view(); ex.status_view(); assert info_calls(fake) - c0 <= 1   # UI view MAY be cached


def test_attestation_revoked_between_jobs_blocks_next_job(tmp_path):
    cfg, s = mk(tmp_path); attest(cfg); fake = fd_for(cfg); ex = ex_for(cfg, fake)
    assert ex.run("python_unittest", None, files(), 30).status == "OK"
    Path(cfg.runsc_path).write_bytes(b"swapped binary")        # within the old 30 s cache window
    r = ex.run("python_unittest", None, files(), 30); assert r.status == "BLOCKED" and "runtime_manifest" in r.detail
    assert len(fake.popens) == 1


# ------------------------------------------------------------------ job execution
def test_run_blocked_when_unqualified(tmp_path):
    cfg, s = mk(tmp_path); fake = fd_for(cfg); r = ex_for(cfg, fake).run("python_unittest", None, files(), 30)
    assert r.status == "BLOCKED" and not fake.popens


def test_run_success_hardening_and_auto_cleanup(tmp_path):
    cfg, s = mk(tmp_path); attest(cfg); fake = fd_for(cfg); fake.job = (0, b"Ran 1 test OK\n")
    r = ex_for(cfg, fake).run("python_unittest", "tests", files(**{"test_a.py": b"x=1\n", "pkg__m.py": b"y=2\n"}), 30)
    assert r.status == "OK" and "Ran 1 test" in r.output and r.cleanup == "verified"
    argv = fake.popens[0]; j = " ".join(argv)
    for must in ["--network none", "--read-only", "--cap-drop ALL", "no-new-privileges", "--runtime runsc", "--pids-limit 96", "--user 65532:65532", "--memory 1024m", "--memory-swap 1024m",
                 "--ipc private", "--rm", "--cpus 1.0", "--label agent.sandbox=1", "--label agent.task="]: assert must in j, must
    for never in ["--privileged", "docker.sock", "--pid host", "--network host", "--cap-add", "--device", "--mount", "-v ", "--volume", "--publish", "-p "]: assert never not in j, never
    assert argv[:3] == [cfg.docker_bin, "--host", "unix://" + cfg.docker_socket]
    t = tar_names(fake.stdins[0]); assert set(t) == {"test_a.py", "pkg/m.py"} and t["pkg/m.py"] == b"y=2\n"
    assert fake.containers == {}                                           # ordinary path leaves nothing behind


def test_no_system_socket_in_any_docker_call(tmp_path):
    cfg, s = mk(tmp_path); attest(cfg); fake = fd_for(cfg); ex_for(cfg, fake).run("python_compile", None, files(), 30)
    for argv in fake.calls + fake.popens:
        assert argv[1] == "--host" and argv[2] == "unix://" + cfg.docker_socket and "/run/docker.sock" not in " ".join(argv)


def test_clean_env_never_inherits_docker_settings(monkeypatch):
    for k in ("DOCKER_HOST", "DOCKER_CONTEXT", "DOCKER_CONFIG", "DOCKER_TLS_VERIFY"): monkeypatch.setenv(k, "leak")
    e = clean_env("/tmp/cfg"); assert set(e) == {"PATH", "HOME", "DOCKER_CONFIG"} and e["DOCKER_CONFIG"] == "/tmp/cfg"


@pytest.mark.parametrize("bad", ["../x.py", "/etc/passwd", "a/../../b", ".env", "a\\b", ".git/config", "id_rsa"])
def test_tar_rejects_bad_paths(bad):
    with pytest.raises(PathError): build_tar([{"path": bad, "mode": 0o644, "data": ""}], 65532)


def test_run_rejects_bad_input_without_starting_anything(tmp_path):
    cfg, s = mk(tmp_path); attest(cfg); fake = fd_for(cfg); ex = ex_for(cfg, fake)
    assert ex.run("python_unittest", "../../etc", files(), 30).status == "ERROR"
    assert ex.run("python_compile", "x", files(), 30).status == "ERROR"
    assert ex.run("python_unittest", None, [{"path": "../x", "mode": 0, "data": ""}], 30).status == "ERROR"
    assert ex.run("rm -rf /", None, files(), 30).status == "BLOCKED"
    assert not fake.popens and not ex.lock.locked()                     # the single job slot is always released


def test_template_not_in_attestation_blocked(tmp_path):
    cfg, s = mk(tmp_path); attest(cfg, templates=["python_compile"]); fake = fd_for(cfg)
    assert ex_for(cfg, fake).run("python_unittest", None, files(), 30).status == "BLOCKED" and not fake.popens


def test_memory_admission_defer_and_block(tmp_path):
    cfg, s = mk(tmp_path); attest(cfg); fake = fd_for(cfg)
    r = ex_for(cfg, fake, avail=3000).run("python_unittest", None, files(), 30)
    assert (r.status, r.shortfall_mib) == ("DEFERRED", 422) and not fake.popens
    assert ex_for(cfg, fake, avail=9000, psi=(15.0, 0.0)).run("python_unittest", None, files(), 30).status == "DEFERRED"
    assert ex_for(cfg, fake, avail=3422).run("python_unittest", None, files(), 30).status == "OK"


def test_second_job_is_busy_and_early_admission_does_not_read_workspace(tmp_path):
    cfg, s = mk(tmp_path); attest(cfg); fake = fd_for(cfg); fake.job_duration = 0.4; ex = ex_for(cfg, fake); out = []
    t = threading.Thread(target=lambda: out.append(ex.run("python_unittest", None, files(), 30))); t.start(); time.sleep(0.15)
    assert ex.begin("aaaaaaaaaaaaaaaa", "python_unittest").status == "BUSY"; t.join(); assert out[0].status == "OK"


# ------------------------------------------------------------------ timeouts, output, cancellation, watchdog
def test_timeout_kills_and_removes_container(tmp_path):
    cfg, s = mk(tmp_path); attest(cfg); fake = fd_for(cfg); fake.job_hang = True
    r = ex_for(cfg, fake).run("python_unittest", None, files(), 1)
    assert r.status == "TIMED_OUT" and r.cleanup == "verified" and fake.rm and fake.containers == {}


def test_output_limit_is_a_failure_even_if_child_exits_zero(tmp_path):
    cfg, s = mk(tmp_path); attest(cfg); fake = fd_for(cfg); fake.flood = True; fake.job = (0, b"")
    r = ex_for(cfg, fake).run("python_unittest", None, files(), 30)
    assert r.status == "FAILED" and r.truncated and "output limit" in r.detail and len(r.output) <= cfg.limits.output_display_bytes
    assert fake.containers == {}


def test_cancel_during_execution(tmp_path):
    cfg, s = mk(tmp_path); attest(cfg); fake = fd_for(cfg); fake.job_hang = True; ex = ex_for(cfg, fake); out = []
    t = threading.Thread(target=lambda: out.append(ex.run("python_unittest", None, files(), 30, task_id="1111111111111111"))); t.start()
    for _ in range(100):
        if fake.containers: break
        time.sleep(0.02)
    assert ex.cancel("1111111111111111"); t.join(10)
    assert out[0].status == "CANCELLED" and out[0].cleanup == "verified" and fake.containers == {}
    assert ex.cancel("1111111111111111") is False and not ex.lock.locked()


def test_cancel_before_start_and_unknown_task(tmp_path):
    cfg, s = mk(tmp_path); attest(cfg); fake = fd_for(cfg); ex = ex_for(cfg, fake)
    t = ex.begin("2222222222222222", "python_unittest"); assert ex.cancel("2222222222222222")
    sp = Spool(cfg.spool_dir, 65532); sp.add("a.py", 0o644, base64.b64encode(b"x").decode())
    assert t.run(sp.finish(), None, 30).status == "CANCELLED" and not fake.popens
    assert ex.cancel("9999999999999999") is False


def test_runtime_watchdog_aborts_on_memory_drop(tmp_path):
    cfg, s = mk(tmp_path); attest(cfg); fake = fd_for(cfg); fake.job_duration = 0.5; seq = iter([8000] * 3 + [500] * 1000)
    ex = Executor(cfg, fake, meminfo=lambda: (next(seq), 15761), psi=lambda: (0.0, 0.0), watchdog_interval=0.01); ex.reconciled = True
    r = ex.run("python_unittest", None, files(), 30); assert r.status == "ABORTED" and "abort floor" in r.detail and fake.containers == {}


def test_runtime_watchdog_aborts_on_psi(tmp_path):
    cfg, s = mk(tmp_path); attest(cfg); fake = fd_for(cfg); fake.job_duration = 0.5; n = {"i": 0}
    def psi(): n["i"] += 1; return (0.0, 0.0) if n["i"] <= 2 else (0.0, 9.0)
    ex = Executor(cfg, fake, meminfo=lambda: (9000, 15761), psi=psi, watchdog_interval=0.01); ex.reconciled = True
    r = ex.run("python_unittest", None, files(), 30); assert r.status == "ABORTED" and "PSI" in r.detail


def test_watchdog_monitoring_failure_fails_safe(tmp_path):
    cfg, s = mk(tmp_path); attest(cfg); fake = fd_for(cfg); fake.job_duration = 0.6; calls = {"n": 0}
    def mem():
        calls["n"] += 1
        if calls["n"] <= 3: return 9000, 15761                # admission + verify reads succeed
        raise OSError("/proc/meminfo unreadable")
    ex = Executor(cfg, fake, meminfo=mem, psi=lambda: (0.0, 0.0), watchdog_interval=0.01); ex.reconciled = True
    r = ex.run("python_unittest", None, files(), 30)
    assert r.status == "ABORTED" and "monitoring failed" in r.detail and fake.containers == {}       # silently continuing unprotected is NOT allowed


def test_unexpected_daemon_disappearance_mid_run(tmp_path):
    cfg, s = mk(tmp_path); attest(cfg); fake = fd_for(cfg); fake.job_hang = True; ex = ex_for(cfg, fake); ex.watchdog_interval = 0.01; out = []
    t = threading.Thread(target=lambda: out.append(ex.run("python_unittest", None, files(), 5))); t.start()
    for _ in range(100):
        if fake.containers: break
        time.sleep(0.02)
    fake.daemon_down = True; t.join(15)
    r = out[0]; assert r.status in ("ABORTED", "TIMED_OUT") and r.cleanup == "failed" and ex.reconciled is False   # cannot prove removal => unreconciled
    fake.daemon_down = False
    assert ex.begin("3333333333333333", "python_unittest") is not None and ex.reconciled is True                # reconciliation repairs it
    assert fake.containers == {}


# ------------------------------------------------------------------ cleanup, orphans, reconciliation
def test_cleanup_failure_blocks_next_admission_until_reconciled(tmp_path):
    cfg, s = mk(tmp_path); attest(cfg); fake = fd_for(cfg); ex = ex_for(cfg, fake); fake.fail_rm = True; fake.job_hang = True
    r = ex.run("python_unittest", None, files(), 1)
    assert r.status == "TIMED_OUT" and r.cleanup == "failed" and ex.reconciled is False and ex.cleanup_failures
    assert sum(1 for c in fake.calls if c[3] == "rm") >= cfg.cleanup_retries                 # bounded retries were made
    r2 = ex.run("python_unittest", None, files(), 30); assert r2.status == "BLOCKED" and "reconciled_no_orphans" in r2.detail
    n = len(fake.popens); fake.fail_rm = False; fake.job_hang = False
    r3 = ex.run("python_unittest", None, files(), 30); assert r3.status == "OK" and ex.reconciled and len(fake.popens) == n + 1 and fake.containers == {}


def test_cleanup_when_container_already_gone_is_success(tmp_path):
    cfg, s = mk(tmp_path); fake = fd_for(cfg); ex = ex_for(cfg, fake)
    c = ex.remove_verified("agent-never-existed"); assert c.ok and c.attempts == 1             # rm rc 1 but verified absent
    fake.fail_ps = True; c = ex.remove_verified("agent-x"); assert not c.ok and ex.reconciled is False   # cannot verify => failure


def test_repeated_cleanup_failure_is_bounded_and_reported(tmp_path):
    cfg, s = mk(tmp_path); fake = fd_for(cfg); ex = ex_for(cfg, fake)
    fake.add_orphan("agent-57c0c0de5700"); fake.fail_rm = True
    c = ex.remove_verified("agent-57c0c0de5700"); assert not c.ok and c.attempts == cfg.cleanup_retries and "agent-57c0c0de5700" in ex.cleanup_failures
    rep = ex.reconcile(); assert rep["failed"] == ["agent-57c0c0de5700"] and ex.reconciled is False


def test_startup_reconciliation_removes_orphans_and_ignores_foreign_containers(tmp_path):
    cfg, s = mk(tmp_path); fake = fd_for(cfg); ex = ex_for(cfg, fake, reconciled=False)
    fake.add_orphan("agent-0f0f0f0f0001", "aaaaaaaaaaaaaaaa"); fake.add_orphan("agent-0f0f0f0f0002", "bbbbbbbbbbbbbbbb")
    other = fake.add_orphan("someones-container"); other.cfg["labels"] = ["other=1"]            # no agent.sandbox label: not ours
    rep = ex.reconcile()
    assert sorted(rep["removed"]) == ["agent-0f0f0f0f0001", "agent-0f0f0f0f0002"] and {f["task"] for f in rep["found"]} == {"aaaaaaaaaaaaaaaa", "bbbbbbbbbbbbbbbb"}
    assert ex.reconciled and list(fake.containers) == ["someones-container"]


def test_runner_restart_with_unresolved_jobs(tmp_path):
    cfg, s = mk(tmp_path); attest(cfg); fake = fd_for(cfg)
    fake.add_orphan("agent-9e9e9e9e9e9e", "cccccccccccccccc")                          # left by a crashed runner
    ex2 = ex_for(cfg, fake, reconciled=False)                                                 # new process: nothing known, not yet reconciled
    r = ex2.run("python_unittest", None, files(), 30)
    assert r.status == "OK" and ex2.reconciled and "agent-9e9e9e9e9e9e" not in fake.containers


def test_reconcile_with_daemon_down_stays_unreconciled(tmp_path):
    cfg, s = mk(tmp_path); fake = fd_for(cfg); ex = ex_for(cfg, fake, reconciled=False); fake.daemon_down = True
    assert "error" in ex.reconcile() and ex.reconciled is False


# ------------------------------------------------------------------ stateful double realism + the old lifecycle bug
def test_fake_docker_is_stateful():
    f = FakeDocker(); argv = ["docker", "--host", "unix:///x", "run", "-i", "--name", "c1", "--label", "agent.sandbox=1", IMAGE, "python"]
    assert f.run(["docker", "--host", "u", "inspect", "c1"], timeout=1).rc == 1                    # nonexistent
    p = f.popen(argv); assert f.get("c1").state == "running"
    assert f.run(["docker", "--host", "u", "inspect", "c1"], timeout=1).rc == 0
    p.stdin.close(); p.wait(2); assert f.get("c1").state == "exited" and f.run(["docker", "--host", "u", "inspect", "c1"], timeout=1).rc == 0
    assert f.run(["docker", "--host", "u", "rm", "-f", "c1"], timeout=1).rc == 0 and f.get("c1") is None   # removed
    assert f.run(["docker", "--host", "u", "inspect", "c1"], timeout=1).rc == 1
    assert f.run(["docker", "--host", "u", "rm", "-f", "c1"], timeout=1).rc == 1                    # removing twice fails like Docker
    argv_rm = [a for a in argv if True]; argv_rm.insert(4, "--rm"); argv_rm[argv_rm.index("c1")] = "c2"
    p = f.popen(argv_rm); p.stdin.close(); p.wait(2); assert f.get("c2") is None                    # --rm removes at exit


def test_regression_old_lifecycle_fails_against_stateful_double(tmp_path):
    """The OLD behaviour: `_exec` unconditionally removed the container, then the qualifier inspected it. Against a double that
    tracks state, that inspection MUST fail; this test proves the double would have caught the bug."""
    cfg, s = mk(tmp_path); fake = fd_for(cfg); ex = ex_for(cfg, fake)
    argv = ex.job_argv("agent-q-old", "", None, remove=False, code=["python", "-I", "-c", "print('x')"])
    ex._exec(argv, "agent-q-old", b"", 10, keep=True)                         # new behaviour: container preserved
    assert ex.docker("inspect", "agent-q-old").rc == 0
    ex.docker("rm", "-f", "agent-q-old")                                         # what the old _exec did at its end ...
    assert ex.docker("inspect", "agent-q-old").rc == 1                           # ... after which inspection cannot succeed


def test_exec_keep_true_preserves_and_default_removes(tmp_path):
    cfg, s = mk(tmp_path); fake = fd_for(cfg); ex = ex_for(cfg, fake)
    a = ex.job_argv("agent-k", "", None, remove=False, code=["python", "-I", "-c", "print('x')"]); ex._exec(a, "agent-k", b"", 10, keep=True)
    assert fake.get("agent-k").state == "exited"; assert ex.remove_verified("agent-k").ok and fake.get("agent-k") is None
    b = ex.job_argv("agent-d", "", None, remove=False, code=["python", "-I", "-c", "print('x')"]); r = ex._exec(b, "agent-d", b"", 10)
    assert r.cleanup == "verified" and fake.get("agent-d") is None and ("removed", "agent-d") in fake.history


# ------------------------------------------------------------------ qualification (evidence model) against the stateful double
def qualifier(tmp_path, **tweak):
    cfg, s = mk(tmp_path); fake = fd_for(cfg); fake.by_content = True
    for k, v in tweak.items():
        if k == "enforce": fake.enforce.update(v)
        else: setattr(fake, k, v)
    cfg = RunnerConfig(**{**cfg.__dict__, "service_cgroup": "/sys/fs/cgroup" + fake.cgroup_prefix, "lock_path": str(tmp_path / "runner.lock")})
    ex = ex_for(cfg, fake)
    return Qualifier(ex, cgroups=FakeCgroups(fake), loop_timeout=0.3, hold_timeout=5), cfg, fake


def test_qualification_passes_with_full_evidence(tmp_path):
    q, cfg, fake = qualifier(tmp_path); (tmp_path / "x").mkdir(); r = q.run()
    assert r["qualified"], r; a = r["attestation"]
    assert a["schema_version"] == SCHEMA and set(a["evidence"]) == set(GATES) and all(e["passed"] and e["facts"] for e in a["evidence"].values())
    ev = a["evidence"]
    assert ev["memory_enforcement"]["facts"]["oom_killed"] is True and ev["memory_enforcement"]["facts"]["cgroup_memory_max"] == str(128 * 1024 * 1024)
    assert ev["pids_enforcement"]["facts"]["pids_events_max"] > 0 and ev["cpu_enforcement"]["facts"]["nr_throttled"] > 0
    assert ev["cgroup_membership"]["facts"]["under_worker_service"] is True and ev["workload_identity"]["facts"]["uid"] == 65532
    assert a["measured"] == {"engine_idle_mib": 400, "job_peak_mib": 702, "job_overhead_mib": 190, "runner_rss_mib": a["measured"]["runner_rss_mib"]}
    assert fake.containers == {}                                                  # every qualification container removed
    Path(cfg.attestation_path).write_text(json.dumps(a)); os.chmod(cfg.attestation_path, 0o644)
    assert ex_for(cfg, fd_for(cfg)).verify()["qualified"]                      # the verifier accepts exactly what the qualifier produced


@pytest.mark.parametrize("tweak,gate", [
    ({"enforce": {"memory": False}}, "memory_enforcement"), ({"enforce": {"pids": False}}, "pids_enforcement"), ({"enforce": {"cpu": False}}, "cpu_enforcement"),
    ({"net": b"NET ['CONNECTED 127.0.0.1', 'BLOCKED', 'BLOCKED', 'BLOCKED'] IFACES []\n"}, "network_isolation"),
    ({"net": b"NET ['BLOCKED', 'BLOCKED', 'BLOCKED', 'BLOCKED'] IFACES ['eth0']\n"}, "network_isolation"),
    ({"kernel_string": b"KERNEL Linux version %s\n" % platform.release().encode()}, "runtime_identity"),
    ({"ident": b'IDENT {"uid":0,"gid":0,"capeff":"0000000000000000","nnp":1}\n'}, "workload_identity"),
    ({"ident": b'IDENT {"uid":65532,"gid":65532,"capeff":"000001ffffffffff","nnp":1}\n'}, "workload_identity"),
    ({"ident": b'IDENT {"uid":65532,"gid":65532,"capeff":"0000000000000000","nnp":0}\n'}, "workload_identity"),
    ({"fs": b'FS {"/var/run/docker.sock": true, "/home": false, "/run/docker.sock": false, "/run/user": false, "rootfs_writable": false, "work_writable": true}\n'}, "fs_isolation"),
    ({"fs": b'FS {"/var/run/docker.sock": false, "/home": false, "/run/docker.sock": false, "/run/user": false, "rootfs_writable": true, "work_writable": true}\n'}, "fs_isolation")])
def test_qualification_hard_gates_no_fallback(tmp_path, tweak, gate):
    q, cfg, fake = qualifier(tmp_path, **tweak); r = q.run()
    assert r["qualified"] is False and r["attestation"]["evidence"][gate]["passed"] is False, r["attestation"]["evidence"][gate]
    Path(cfg.attestation_path).write_text(json.dumps(r["attestation"])); os.chmod(cfg.attestation_path, 0o644)
    assert not ex_for(cfg, fd_for(cfg)).verify()["qualified"] and fake.containers == {}


def test_memory_gate_requires_the_mechanism_not_just_a_dead_process(tmp_path):
    """Process exit 137 without OOMKilled/cgroup limit is NOT proof. Simulate a runtime where the job dies for another reason."""
    q, cfg, fake = qualifier(tmp_path)
    orig = fake.run
    def no_oom(argv, *, timeout, input=None):
        r = orig(argv, timeout=timeout, input=input)
        if argv[3] == "inspect" and r.rc == 0:
            d = json.loads(r.out); d[0]["State"]["OOMKilled"] = False; return type(r)(0, json.dumps(d).encode())
        return r
    fake.run = no_oom
    g = q.g_memory(); assert g.passed is False and g.facts["oom_killed"] is False and g.facts["hog_exit"] == 137


def test_cgroup_limit_not_visible_fails_even_if_job_died(tmp_path):
    q, cfg, fake = qualifier(tmp_path); fake.enforce["memory"] = True
    cg = FakeCgroups(fake); orig = cg.read
    cg.read = lambda p, n: "max" if n == "memory.max" else orig(p, n); q.cg = cg
    assert q.g_memory().passed is False


def test_cgroup_membership_outside_worker_subtree_fails(tmp_path):
    q, cfg, fake = qualifier(tmp_path, cgroup_prefix="/system.slice/docker.service"); q.ex.cfg  # container landed in a foreign cgroup
    cfg2 = RunnerConfig(**{**q.ex.cfg.__dict__, "service_cgroup": "/sys/fs/cgroup/user.slice/user-985.slice/user@985.service/interllm-engine.service"})
    q.ex.cfg = cfg2; g = q.g_cgroup_membership(); assert g.passed is False and g.facts["under_worker_service"] is False


def test_inspection_failure_never_qualifies(tmp_path):
    q, cfg, fake = qualifier(tmp_path); orig = fake.run
    fake.run = lambda argv, *, timeout, input=None: type(orig(["docker", "--host", "u", "ps"], timeout=1))(1, b"", b"x") if argv[3] == "inspect" else orig(argv, timeout=timeout, input=input)
    r = q.run(); assert r["qualified"] is False
    for g in ("memory_enforcement", "security_settings", "runtime_identity", "network_isolation"): assert r["attestation"]["evidence"][g]["passed"] is False
    assert fake.containers == {}                                                             # guaranteed cleanup even when inspection failed


@pytest.mark.parametrize("mut", ["runtime", "network", "privileged", "mounts", "readonly", "capdrop", "pids", "memory", "swap", "cpu", "secopt", "devices", "pidmode"])
def test_security_settings_are_all_verified(tmp_path, mut):
    q, cfg, fake = qualifier(tmp_path)
    def m(d):
        hc = d["HostConfig"]
        {"runtime": lambda: hc.update(Runtime="runc"), "network": lambda: hc.update(NetworkMode="bridge"), "privileged": lambda: hc.update(Privileged=True),
         "mounts": lambda: d.update(Mounts=[{"Source": "/home"}]), "readonly": lambda: hc.update(ReadonlyRootfs=False), "capdrop": lambda: hc.update(CapDrop=None),
         "pids": lambda: hc.update(PidsLimit=0), "memory": lambda: hc.update(Memory=0), "swap": lambda: hc.update(MemorySwap=-1), "cpu": lambda: hc.update(NanoCpus=0),
         "secopt": lambda: hc.update(SecurityOpt=None), "devices": lambda: hc.update(Devices=[{"PathOnHost": "/dev/kvm"}]), "pidmode": lambda: hc.update(PidMode="host")}[mut]()
    fake.inspect_mut = m; g = q.g_security(); assert g.passed is False


@pytest.mark.parametrize("what", ["no_service_cgroup", "no_overhead", "negative"])
def test_missing_or_ambiguous_measurement_fails_never_guessed(tmp_path, what):
    q, cfg, fake = qualifier(tmp_path)
    if what == "no_service_cgroup": q.cg.service_memory_mib = lambda: (_ for _ in ()).throw(OSError("no cgroup"))
    if what == "no_overhead": fake.extra_mem = 0; q.cg.service_memory_mib = lambda: 400 if not any(c.state == "running" for c in fake.containers.values()) else 400 + 512
    if what == "negative": q.cg.service_memory_mib = lambda: 400 if not any(c.state == "running" for c in fake.containers.values()) else 300
    m, why = q.measure(); assert m == {} and why
    r = q.run(); assert r["qualified"] is False and r["attestation"]["measured"] == {}


def test_leftover_container_fails_cleanup_gate(tmp_path):
    q, cfg, fake = qualifier(tmp_path); fake.add_orphan("agent-q-1ea41ea41e"); fake.containers["agent-q-1ea41ea41e"].cfg["labels"].append("agent.sandbox=1")
    fake.fail_rm = False; r = q.run(); assert r["reconcile"]["removed"] == ["agent-q-1ea41ea41e"] and r["qualified"]
    q2, cfg2, fake2 = qualifier(tmp_path / "b") if (tmp_path / "b").mkdir() is None else None
    fake2.fail_rm = True; r2 = q2.run(); assert r2["qualified"] is False


def test_qualification_refuses_when_verification_fails(tmp_path):
    cfg, s = mk(tmp_path); fake = fd_for(cfg); fake.info["SecurityOptions"] = ["name=seccomp"]
    r = Qualifier(ex_for(cfg, fake), cgroups=FakeCgroups(fake)).run(); assert r["qualified"] is False and "failed" in r and not fake.popens


# ------------------------------------------------------------------ workspace streaming and memory accounting
@pytest.mark.parametrize("n,expect", [(0, 0), (1, 1), (2, 2), (3, 3), (4, 4), (2 * 1024 * 1024, 2 * 1024 * 1024), (2 * 1024 * 1024 + 1, 2 * 1024 * 1024 + 1)])
def test_decoded_len_exact_including_padding(n, expect):
    assert decoded_len(base64.b64encode(b"x" * n).decode()) == expect


@pytest.mark.parametrize("bad", ["abc", "ab=c", "a===", "ab cd", "ab\ncd", "=abc", "é" * 4])
def test_decoded_len_rejects_noncanonical(bad):
    with pytest.raises(ValueError): decoded_len(bad)


def b64(n): return base64.b64encode(b"a" * n).decode()


def test_spool_small_multi_and_nearlimit(tmp_path):
    sp = Spool(str(tmp_path), 65532, max_total=1 * 1024 * 1024, max_file=300 * 1024)
    sp.add("a.txt", 0o644, b64(1))
    for i in range(3): sp.add(f"d/f{i}.py", 0o755, b64(300 * 1024 - 1) if i < 2 else b64(300 * 1024 - 3))
    assert sp.total == 1 + 2 * (300 * 1024 - 1) + 300 * 1024 - 3
    fh = sp.finish(); import tarfile
    with tarfile.open(fileobj=fh) as t:
        m = {x.name: x for x in t.getmembers()}; assert set(m) == {"a.txt", "d/f0.py", "d/f1.py", "d/f2.py"} and m["d/f0.py"].mode == 0o755 and m["a.txt"].uid == 65532
    sp.close()


@pytest.mark.parametrize("make", ["file", "total", "count", "dup", "case_dup", "b64", "unpadded", "path"])
def test_spool_rejects(tmp_path, make):
    sp = Spool(str(tmp_path), 1, max_total=2000, max_file=1000, max_files=3)
    sp.add("a", 0o644, b64(900))
    with pytest.raises(PathError):
        if make == "file": sp.add("b", 0o644, b64(1001))
        if make == "total": sp.add("b", 0o644, b64(900)); sp.add("c", 0o644, b64(900))
        if make == "count": sp.add("b", 0o644, b64(1)); sp.add("c", 0o644, b64(1)); sp.add("d", 0o644, b64(1))
        if make == "dup": sp.add("a", 0o644, b64(1))
        if make == "case_dup": sp.add("A", 0o644, b64(1))
        if make == "b64": sp.add("b", 0o644, "!!!!")
        if make == "unpadded": sp.add("b", 0o644, "YQ")
        if make == "path": sp.add("../b", 0o644, b64(1))
    sp.close()


def test_spool_never_holds_the_workspace_in_memory(tmp_path):
    """Measured: stream 40 x 1 MiB (40 MiB raw) through the spool; peak traced memory must stay near one file, not the workspace."""
    data = base64.b64encode(os.urandom(1024 * 1024)).decode(); sp = Spool(str(tmp_path), 1)
    tracemalloc.start(); tracemalloc.reset_peak()
    for i in range(40): sp.add(f"f{i}.bin", 0o644, data)
    fh = sp.finish(); _, peak = tracemalloc.get_traced_memory(); tracemalloc.stop()
    assert sp.total == 40 * 1024 * 1024 and sp.size >= sp.total and peak < 10 * 1024 * 1024, f"peak={peak}"
    assert fh.read(65536)
    print(f"MEASURED spool peak: {peak/1024/1024:.2f} MiB for {sp.total/1024/1024:.0f} MiB workspace")
    sp.close()


def test_spool_file_is_unlinked_and_cleaned(tmp_path):
    sp = Spool(str(tmp_path), 1); sp.add("a", 0o644, b64(10)); assert list(tmp_path.iterdir()) == []   # no named file anywhere
    sp.close(); assert list(tmp_path.iterdir()) == []


def test_run_streams_from_spool_into_container_stdin(tmp_path):
    cfg, s = mk(tmp_path); attest(cfg); fake = fd_for(cfg); big = os.urandom(900 * 1024)
    r = ex_for(cfg, fake).run("python_unittest", None, files(**{f"f{i}.bin": big for i in range(5)}), 30)
    assert r.status == "OK" and len(tar_names(fake.stdins[0])) == 5


# ================================================================== revision 5: lifecycle, coordination, qualification hardening
import re
from runner.server import Server
import subprocess as _sp, sys as _sys
from runner import qualify as QM
from runner.lock import LockHeld, ProcessLock
from runner.spawn import Pump

CID = lambda n: fake_id(n)


def fake_id(name): return (name.encode().hex() * 8)[:64]


def calls_of(fake, *subs): return [c for c in fake.calls if c[3] in subs]


@pytest.mark.parametrize("break_it", ["data_root", "forbidden_id", "not_rootless", "daemon_down", "socket_missing", "wrong_runtime_path"])
def test_reconcile_validates_daemon_before_listing_or_removing_anything(tmp_path, break_it):
    cfg, s = mk(tmp_path); fake = fd_for(cfg); fake.add_orphan("agent-0f0f0f0f0001")                      # a removable-looking orphan exists
    if break_it == "data_root": fake.info["DockerRootDir"] = "/var/lib/docker"
    if break_it == "forbidden_id": cfg = RunnerConfig(**{**cfg.__dict__, "forbidden_daemon_ids": (fake.info["ID"],)})
    if break_it == "not_rootless": fake.info["SecurityOptions"] = ["name=seccomp"]
    if break_it == "daemon_down": fake.daemon_down = True
    if break_it == "socket_missing": cfg = RunnerConfig(**{**cfg.__dict__, "docker_socket": str(tmp_path / "gone.sock")})
    if break_it == "wrong_runtime_path": fake.info["Runtimes"]["runsc"]["path"] = "/usr/bin/runsc"
    ex = ex_for(cfg, fake); assert not Path(cfg.attestation_path).exists()                                # no attestation at all: the gate must still hold
    rep = ex.reconcile()
    assert rep.get("error") and ex.reconciled is False and fake.get("agent-0f0f0f0f0001") is not None
    assert not calls_of(fake, "rm") and not [c for c in calls_of(fake, "ps") if "label=agent.sandbox=1" in c]        # nothing was listed for cleanup, nothing removed


def test_reconcile_removes_only_provable_orphans_by_full_container_id(tmp_path):
    cfg, s = mk(tmp_path); fake = fd_for(cfg); ours = fake.add_orphan("agent-0f0f0f0f0001")
    foreign_image = fake.add_orphan("agent-0f0f0f0f0002"); foreign_image.cfg["image"] = "sha256:" + "b" * 64          # same label+name pattern, different image
    fake.add_orphan("agent-not-hex-name")                                                                  # label but not a name this project generates
    ex = ex_for(cfg, fake); rep = ex.reconcile()
    assert rep["removed"] == ["agent-0f0f0f0f0001"] and sorted(rep["refused"]) == ["agent-0f0f0f0f0002", "agent-not-hex-name"] and ex.reconciled is False      # refusals keep it unreconciled
    assert fake.get("agent-0f0f0f0f0002") is not None and fake.get("agent-not-hex-name") is not None
    assert fake.rm == [ours.id] and re.fullmatch(r"[0-9a-f]{64}", fake.rm[0])                                          # removal addressed by stable full ID, never by name


def test_failed_cleanup_prevents_reconciled_and_qualification_ok(tmp_path):
    q, cfg, fake = qualifier(tmp_path); fake.add_orphan("agent-0f0f0f0f0001"); fake.fail_rm = True
    r = q.run(); assert r["qualified"] is False and r.get("reconciled") is False and "reconciliation" in r["reason"]
    q, cfg, fake = qualifier(tmp_path / "b" if (tmp_path / "b").mkdir() is None else tmp_path)                       # final cleanup failing after fixtures also blocks OK
    real = q.ex.reconcile; n = {"c": 0}
    def flaky():
        n["c"] += 1; rep = real()
        if n["c"] >= 2: q.ex.reconciled = False; return rep | {"error": "final listing failed"}
        return rep
    q.ex.reconcile = flaky; r = q.run(); assert r["qualified"] is False and r["reconciled"] is False


def test_qualification_never_starts_fixtures_when_daemon_is_not_validated(tmp_path):
    q, cfg, fake = qualifier(tmp_path); fake.info["DockerRootDir"] = "/var/lib/docker"
    r = q.run(); assert r["qualified"] is False and "nothing was listed, removed or run" in r["reason"] and not fake.popens and not calls_of(fake, "rm")


def test_serving_runner_and_qualification_exclude_each_other(tmp_path):
    q, cfg, fake = qualifier(tmp_path); held = ProcessLock(cfg.effective_lock_path()).acquire()                      # 'the serving runner'
    fake.add_orphan("agent-0f0f0f0f0001"); r = q.run()
    assert r["qualified"] is False and "coordination" in r["reason"] and fake.get("agent-0f0f0f0f0001") is not None and not calls_of(fake, "rm")   # qualification removed nothing of the live runner's
    held.release(); assert q.run()["reconciled"] is True                                                             # free again afterwards
    with ProcessLock(cfg.effective_lock_path()):
        with pytest.raises(LockHeld): ProcessLock(cfg.effective_lock_path()).acquire()
    with pytest.raises(LockHeld): ProcessLock("relative").acquire()


def test_server_refuses_to_serve_while_qualification_holds_the_lock(tmp_path):
    cfg, s = mk(tmp_path); fake = fd_for(cfg); ex = ex_for(cfg, fake); fake.add_orphan("agent-0f0f0f0f0001")
    srv = Server(cfg, ex, b"t" * 32, log=lambda *a: None); sock = socket.socket(socket.AF_UNIX); sock.bind(str(tmp_path / "ipc.sock"))
    with ProcessLock(cfg.effective_lock_path()):
        with pytest.raises(SystemExit, match="refuses to serve"): srv.serve(sock)
    assert fake.get("agent-0f0f0f0f0001") is not None and not calls_of(fake, "rm")


def test_pump_returns_on_ready_from_a_real_child_that_keeps_running():
    code = "import sys,time;sys.stdout.write('READY\\n');sys.stdout.flush();time.sleep(30)"
    p = _sp.Popen([_sys.executable, "-I", "-c", code], stdout=_sp.PIPE, stderr=_sp.STDOUT)
    try:
        t0 = time.monotonic(); pump = Pump(p.stdout); assert pump.wait_for(b"READY", 10) is True
        assert time.monotonic() - t0 < 5 and p.poll() is None                                    # did NOT wait for EOF or a full 4096-byte buffer
        assert pump.wait_for(b"NEVER", 0.4) is False and p.poll() is None                        # bounded by a monotonic deadline
    finally: p.kill(); p.wait()


def test_held_cleans_up_when_entry_fails(tmp_path):
    q, cfg, fake = qualifier(tmp_path)
    class Boom(Exception): ...
    def bad(argv): raise Boom("spawn failed")
    fake.popen = bad
    with pytest.raises(Boom):
        with QM.Held(q, QM.C_CTL, memory_mib=128, pids=16, cpus=0.5): pass
    assert not q.ex.jobs and not fake.containers and q.cleanup_ok


@pytest.mark.parametrize("p,ok", [("/user.slice/a/b", True), ("/", False), ("", False), ("a/b", False), ("/a//b", False), ("/a/../b", False), ("/a/./b", False), ("/a/b\x00", False), ("/a/b c", False), (None, False)])
def test_cgroup_path_syntax(p, ok): assert (QM.valid_cgroup_rel(p) is not None) is ok


@pytest.mark.parametrize("sc,ok", [("", False), ("relative/x", False), ("/sys/fs/cgroup", False), ("/sys/fs/cgroup2/x", False), ("/etc/x", False), ("/sys/fs/cgroup/../x", False),
                                   ("/sys/fs/cgroup/user.slice/user@1.service/e.service", True)])
def test_service_cgroup_must_be_a_well_formed_path_below_the_root(sc, ok): assert (QM.valid_service_cgroup(sc) is not None) is ok


def test_membership_uses_path_components_and_requires_a_service_cgroup(tmp_path):
    q, cfg, fake = qualifier(tmp_path)
    class H_: running = True; pid = 1
    q.cg.locate = lambda pid: "/user.slice/user-985.slice/user@985.service/interllm-engine.service-evil/c"
    assert q._membership(H_())[1] is False                                                      # '.../interllm-engine.service-evil' is NOT inside '.../interllm-engine.service'
    q.cg.locate = lambda pid: fake.cgroup_prefix + "/docker/c"; assert q._membership(H_())[1] is True
    q.ex.cfg = RunnerConfig(**{**q.ex.cfg.__dict__, "service_cgroup": ""}); assert q._membership(H_())[1] is False       # absent: never proven
    q.ex.cfg = RunnerConfig(**{**q.ex.cfg.__dict__, "service_cgroup": "/sys/fs/cgroup/../etc"}); assert q._membership(H_())[1] is False


def test_cgroup_reader_rejects_escapes_and_malformed_inputs(tmp_path):
    root = tmp_path / "cg"; (root / "a").mkdir(parents=True); (root / "a" / "memory.max").write_text("5\n"); (tmp_path / "cgx").mkdir(); (tmp_path / "cgx" / "memory.max").write_text("evil")
    os.symlink(tmp_path / "cgx", root / "link")
    r = QM.CgroupReader(root=str(root), service_cgroup=str(root / "a")); assert r.read("/a", "memory.max") == "5\n"
    for bad in ("/link", "/../cgx", "/a/../../cgx", "a", ""):
        with pytest.raises(OSError): r.read(bad, "memory.max")                                   # symlink to a sibling directory sharing the string prefix is refused
    with pytest.raises(OSError): r.read("/a", "../memory.max")
    with pytest.raises(OSError): QM.CgroupReader(root=str(root), service_cgroup="").service_memory_mib()
    with pytest.raises(OSError): QM.CgroupReader(root=str(root), service_cgroup="relative").service_memory_mib()


@pytest.mark.parametrize("out,guest", [("KERNEL Linux version 4.4.0 #1 SMP", "4.4.0"), ("KERNEL Linux version 6.8.0-gvisor x", "6.8.0-gvisor"), ("KERNEL Linux version 5.15 x", "5.15"), ("garbage", None), ("", None)])
def test_guest_release_parsed_without_a_hardcoded_version(out, guest): assert QM.guest_release(out) == guest


def test_runtime_identity_fails_when_guest_kernel_equals_host_kernel(tmp_path):
    q, cfg, fake = qualifier(tmp_path); info = json.loads(q.ex.docker("info", "--format", "{{json .}}").out)
    assert q.g_runtime_identity(info).passed
    fake.kernel_string = b"KERNEL Linux version 6.8.0-host #1 SMP\n"; q.ex.kernel = lambda: "6.8.0-host"; assert not q.g_runtime_identity(info).passed      # host kernel leaked into the sandbox
    fake.kernel_string = b"KERNEL Linux version 6.1.0 #1 SMP\n"; q.ex.kernel = lambda: "6.8.0-host"; assert q.g_runtime_identity(info).passed             # a different gVisor-emulated version is fine


def test_network_gate_targets_only_private_fixtures_and_real_ports():
    for forbidden in ("169.254", "1.1.1.1", "8.8.8.8", "metadata", "http"): assert forbidden not in QM.C_NET
    assert "8100" in QM.C_NET and "8089" in QM.C_NET and "@P1@" in QM.C_NET and "@P2@" in QM.C_NET


def test_qualification_stops_after_a_failed_prerequisite_gate(tmp_path):
    q, cfg, fake = qualifier(tmp_path, kernel_string=b"KERNEL Linux version 6.8.0-host #1 SMP\n"); q.ex.kernel = lambda: "6.8.0-host"
    r = q.run(); ev = r["attestation"]["evidence"]
    assert r["qualified"] is False and ev["runtime_identity"]["passed"] is False
    assert all(ev[g]["facts"].get("skipped") for g in ("memory_enforcement", "pids_enforcement", "network_isolation", "fs_isolation"))       # heavier fixtures never ran
    assert not [p for p in fake.popens if "#CANARY:memhog" in " ".join(p)]


# ------------------------------------------------------------------ revision 6: after a failed mandatory gate nothing else may be started
@pytest.mark.parametrize("tweak", [{"kernel_string": b"KERNEL Linux version 6.8.0-host #1 SMP\n"}, {"enforce": {"pids": False}}, {"enforce": {"memory": False}}])
def test_failed_gate_starts_no_template_and_no_measurement(tmp_path, tweak):
    q, cfg, fake = qualifier(tmp_path, **tweak)
    if "kernel_string" in tweak: q.ex.kernel = lambda: "6.8.0-host"
    calls = []
    q._template_ok = lambda t: calls.append(("template", t)) or True
    q.measure = lambda: calls.append(("measure",)) or ({"x": 1}, "")
    r = q.run()
    assert r["qualified"] is False and calls == [], calls                                  # no template execution, no memory measurement
    assert r["attestation"]["templates"] == [] and r["attestation"]["measured"] == {}
    assert any("not started" in n for n in r["attestation"]["notes"])
    assert r["reconciled"] and r["final_reconcile"] is not None                              # cleanup and reconciliation still happened
    assert not [c for c in fake.containers.values()] if hasattr(fake, "containers") else True    # nothing left behind


def test_all_gates_passing_still_runs_templates_and_measurement(tmp_path):
    q, cfg, fake = qualifier(tmp_path); calls = []
    ot, om = q._template_ok, q.measure
    q._template_ok = lambda t: calls.append(t) or ot(t); q.measure = lambda: calls.append("measure") or om()
    r = q.run(); assert r["qualified"], r
    assert calls[-1] == "measure" and len(calls) == len(QM.TEMPLATES) + 1

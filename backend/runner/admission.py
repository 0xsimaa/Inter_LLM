"""Memory admission policy. Pure functions. Thresholds are COMPUTED from measurements recorded in the
operator-installed attestation; with no measurements nothing is admitted (fail closed)."""
from __future__ import annotations

from dataclasses import dataclass

MIB = 1024


@dataclass(frozen=True)
class Policy:
    job_limit_mib: int = 1024
    reserve_floor_mib: int = 2048        # protected host reserve: never consumed by sandbox work
    reserve_fraction: float = 0.125      # ... or 12.5% of MemTotal, whichever is larger
    overhead_safety: float = 1.25
    psi_some_avg10_max: float = 10.0
    psi_full_avg10_abort: float = 5.0
    abort_available_fraction: float = 0.5   # runtime abort below half the protected reserve


@dataclass(frozen=True)
class Measured:
    """All values measured on the real engine under the real runtime at qualification (see qualify.py)."""
    engine_idle_mib: int          # dockerd+containerd+rootlesskit+runner, service cgroup idle
    job_overhead_mib: int         # sentry/gofer/shim overhead of one job beyond the job's own allocation
    job_peak_mib: int             # peak service-cgroup growth of a full-size canary job
    runner_rss_mib: int

    @staticmethod
    def parse(d: dict | None):
        try:
            m = Measured(**{k: int(d[k]) for k in ("engine_idle_mib", "job_overhead_mib", "job_peak_mib", "runner_rss_mib")})
            return m if min(m.engine_idle_mib, m.job_overhead_mib, m.job_peak_mib, m.runner_rss_mib) > 0 else None
        except (TypeError, KeyError, ValueError):
            return None


def reserve_mib(mem_total_mib: int, p: Policy) -> int:
    return max(p.reserve_floor_mib, int(mem_total_mib * p.reserve_fraction))


def required_available_mib(m: Measured, mem_total_mib: int, p: Policy) -> int:
    return p.job_limit_mib + int(m.job_overhead_mib * p.overhead_safety) + reserve_mib(mem_total_mib, p)


@dataclass(frozen=True)
class Decision:
    action: str            # ADMIT | DEFER | BLOCKED
    shortfall_mib: int = 0
    reason: str = ""


def decide(*, mem_available_mib: int, mem_total_mib: int, psi_some_avg10: float, measured: Measured | None, p: Policy = Policy()) -> Decision:
    if measured is None:
        return Decision("BLOCKED", 0, "no measured engine/gVisor/job memory in the attestation; thresholds cannot be computed")
    need = required_available_mib(measured, mem_total_mib, p)
    if psi_some_avg10 >= p.psi_some_avg10_max:
        return Decision("DEFER", 0, f"memory pressure avg10={psi_some_avg10:.1f} >= {p.psi_some_avg10_max}")
    if mem_available_mib < need:
        return Decision("DEFER", need - mem_available_mib, f"available {mem_available_mib} MiB < required {need} MiB")
    return Decision("ADMIT", 0, f"available {mem_available_mib} MiB >= required {need} MiB")


def abort_reason(*, mem_available_mib: int, mem_total_mib: int, psi_full_avg10: float, p: Policy = Policy()) -> str | None:
    floor = int(reserve_mib(mem_total_mib, p) * p.abort_available_fraction)
    if mem_available_mib < floor: return f"MemAvailable {mem_available_mib} MiB below abort floor {floor} MiB"
    if psi_full_avg10 > p.psi_full_avg10_abort: return f"memory PSI full avg10 {psi_full_avg10:.1f} > {p.psi_full_avg10_abort}"
    return None


def should_evict_model(decision: Decision, model_resident: bool, expected_gain_mib: int) -> bool:
    """API-side rule: evict only when the shortfall is real and unloading can plausibly cover it."""
    return decision.action == "DEFER" and decision.shortfall_mib > 0 and model_resident and expected_gain_mib >= decision.shortfall_mib

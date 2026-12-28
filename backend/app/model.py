"""Local model gateway for a llama.cpp `llama-server` (OpenAI-compatible) on loopback."""
from __future__ import annotations

import ipaddress
import json
import threading
import time
from urllib.parse import urlparse

import httpx

from .config import Settings


class ModelUnavailable(Exception): ...
class AdmissionDenied(ModelUnavailable): ...


def mem_available_mib() -> int:
    for line in open("/proc/meminfo"):
        if line.startswith("MemAvailable:"): return int(line.split()[1]) // 1024
    return 0


def unix_socket_path(url: str) -> str | None:
    """`unix:///abs/dir/model.sock` -> the socket path; None for any other URL. The socket must live in a private directory owned by this user (the sandboxed
    model's only door); a socket in a shared or group/world-accessible place is refused."""
    u = urlparse(url)
    if u.scheme != "unix": return None
    path = u.path
    if u.netloc or not path.startswith("/") or not path.endswith(".sock") or ".." in path.split("/") or "\x00" in path or len(path) > 100: raise ValueError("unix endpoint must be unix:///absolute/path/name.sock")
    import os, stat
    try: st = os.lstat(os.path.dirname(path))
    except OSError: raise ValueError("the model socket directory does not exist") from None
    if stat.S_ISLNK(st.st_mode) or not stat.S_ISDIR(st.st_mode) or st.st_uid != os.geteuid() or st.st_mode & 0o077: raise ValueError("the model socket directory must be private (owner-only, mode 0700)")
    return path


def isolation_of(url: str) -> dict:
    """What the UI shows: whether the model runs behind the sandbox's single Unix-socket door."""
    try: sock = unix_socket_path(url)
    except ValueError: sock = None
    if sock: return {"sandboxed": True, "detail": "bubblewrap: no network, no home, read-only models, one private Unix socket"}
    return {"sandboxed": False, "detail": "NOT sandboxed: the model server runs as your user and shares your network (it is bound to loopback only)"}


def validate_endpoint(url: str, allowed_hosts: tuple = ()):
    if unix_socket_path(url): return
    """Loopback only. The single exception is an EXACT, operator-configured internal service name (containerised deployment) whose every resolved
    address is private; global addresses are always refused."""
    u = urlparse(url)
    if u.hostname and u.hostname in allowed_hosts:
        import socket
        if u.scheme != "http": raise ValueError("model endpoint must use http on an internal network")
        try: addrs = {ipaddress.ip_address(a[4][0]) for a in socket.getaddrinfo(u.hostname, u.port or 80, type=socket.SOCK_STREAM)}
        except OSError: return                      # not resolvable yet (service starting): the request path will fail closed
        if not addrs or any(a.is_global or a.is_multicast or a.is_unspecified for a in addrs): raise ValueError("allowed model host resolves to a non-private address")
        return
    if u.scheme != "http" or not u.hostname: raise ValueError("model endpoint must be http://loopback")
    try: ip = ipaddress.ip_address(u.hostname)
    except ValueError:
        if u.hostname != "localhost": raise ValueError("model endpoint must be a loopback address")
        return
    if not ip.is_loopback: raise ValueError("model endpoint must be a loopback address")


class ModelGateway:
    """Serialises requests (one inference slot), enforces memory admission, token and time limits."""
    def __init__(self, settings: Settings):
        self.s = settings
        validate_endpoint(settings.model_endpoint, settings.model_allowed_hosts)
        self.slot = threading.Semaphore(1)
        self.totals = {"requests": 0, "prompt_tokens": 0, "completion_tokens": 0, "seconds": 0.0}
        self.endpoint = settings.model_endpoint; self.client = self._make_client(settings.model_endpoint)

    def _make_client(self, endpoint: str) -> httpx.Client:
        t = httpx.Timeout(self.s.limits.inference_timeout_s, connect=3); sock = unix_socket_path(endpoint)
        if sock: return httpx.Client(base_url="http://model.local", transport=httpx.HTTPTransport(uds=sock), timeout=t)            # the only route to the sandboxed model
        return httpx.Client(base_url=endpoint, timeout=t, trust_env=False)

    def set_endpoint(self, endpoint: str):
        validate_endpoint(endpoint, self.s.model_allowed_hosts); old = self.client; self.client = self._make_client(endpoint); self.endpoint = endpoint; old.close()

    def health(self) -> dict:
        try:
            r = self.client.get("/health", timeout=3)
            ok = r.status_code == 200
            return {"status": "ready" if ok else "loading", "endpoint": self.endpoint, "isolation": isolation_of(self.endpoint), "mem_available_mib": mem_available_mib(), "http": r.status_code}
        except Exception as e:
            return {"status": "offline", "endpoint": self.endpoint, "isolation": isolation_of(self.endpoint), "mem_available_mib": mem_available_mib(), "detail": type(e).__name__}

    # ---- router-mode model management (llama-server --models-dir): used for memory-pressure eviction
    def resident(self) -> bool:
        try:
            r = self.client.get("/models", timeout=3); r.raise_for_status()
            return any(str(m.get("status", {}).get("value")) in ("loaded", "loading") for m in r.json().get("data", []))
        except (httpx.HTTPError, ValueError, AttributeError):
            return False

    def evict(self) -> bool:
        """Unload the model from RAM. It is reloaded lazily by the next chat request (measured ~1.4 s warm)."""
        try:
            with self.slot:          # never unload under an in-flight request
                r = self.client.post("/models/unload", json={"model": self.s.model_name}, timeout=30)
            return r.status_code == 200 and bool(r.json().get("success"))
        except (httpx.HTTPError, ValueError):
            return False

    def chat(self, messages: list[dict], max_tokens: int | None = None, json_mode: bool = True, cancelled=lambda: False) -> dict:
        lim = self.s.limits
        free = mem_available_mib(); floor = lim.min_free_mem_mib
        if free < floor and self.resident(): floor = lim.min_free_mem_resident_mib          # the model's own memory is already committed: only transient buffers are still needed
        if free < floor:
            raise AdmissionDenied(f"memory admission denied: {free} MiB available < {floor} MiB")
        got = False
        deadline = time.monotonic() + lim.inference_timeout_s
        while not got:
            got = self.slot.acquire(timeout=1)
            if cancelled():
                if got: self.slot.release()
                raise ModelUnavailable("cancelled")
            if time.monotonic() > deadline:
                raise ModelUnavailable("inference queue timeout")
        t0 = time.monotonic()
        try:
            body = {"model": self.s.model_name, "messages": messages, "temperature": 0.1, "stream": False,
                    "max_tokens": min(max_tokens or lim.max_gen_tokens, lim.max_gen_tokens)}
            if json_mode: body["response_format"] = {"type": "json_object"}
            try:
                r = self.client.post("/v1/chat/completions", json=body)
                r.raise_for_status()
                d = r.json()
            except (httpx.HTTPError, json.JSONDecodeError) as e:
                kind = "the model is not running" if isinstance(e, (httpx.ConnectError, httpx.ConnectTimeout)) else "the model stopped responding (it may have crashed, been stopped or run out of time)" if isinstance(e, (httpx.HTTPStatusError, httpx.TimeoutException, httpx.RemoteProtocolError, httpx.ReadError)) else "the model gave an unreadable answer"
                raise ModelUnavailable(f"model unavailable: {kind} [{type(e).__name__}]. Nothing was changed; check the Models page, then run the task again.") from e
            u = d.get("usage", {})
            self.totals["requests"] += 1
            self.totals["prompt_tokens"] += u.get("prompt_tokens", 0)
            self.totals["completion_tokens"] += u.get("completion_tokens", 0)
            self.totals["seconds"] += time.monotonic() - t0
            return {"text": d["choices"][0]["message"]["content"], "usage": u, "seconds": time.monotonic() - t0}
        finally:
            self.slot.release()

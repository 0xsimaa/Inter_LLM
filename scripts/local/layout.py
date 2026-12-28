"""Standard local mode: where everything lives, and the environment every service gets. Pure functions, no side effects (except `ensure`).

  source checkout   (editable, wherever you cloned it)  - never executed by the running application
  runtime           $DATA/app/<version>/                read-only copy the services actually run   (a project that edits the checkout cannot change the running app)
  venv              $DATA/venv/                         application-owned Python environment
  config            $CONFIG/                            config.json, approvers.json (public keys), approver key + registry
  data              $DATA/                              database, imports, snapshots, workspaces, models, publisher state
  state             $STATE/                             pid files, logs
  cache             $CACHE/                             downloads, frontend build area
INTERLLM_HOME=<dir> puts all four under one directory (tests, relocatable installs); otherwise the XDG base directories are used."""
from __future__ import annotations

import json
import os
import stat
from dataclasses import dataclass
from pathlib import Path

VERSION_FILE = "VERSION"


@dataclass(frozen=True)
class Layout:
    config: Path; data: Path; state: Path; cache: Path

    @classmethod
    def resolve(cls, env=os.environ) -> "Layout":
        home = env.get("INTERLLM_HOME")
        if home:
            h = Path(home).expanduser().resolve(); return cls(h / "config", h / "data", h / "state", h / "cache")
        xdg = lambda k, d: Path(env.get(k) or Path.home() / d) / "interllm"
        return cls(xdg("XDG_CONFIG_HOME", ".config"), xdg("XDG_DATA_HOME", ".local/share"), xdg("XDG_STATE_HOME", ".local/state"), xdg("XDG_CACHE_HOME", ".cache"))

    # derived paths
    @property
    def venv(self) -> Path: return self.data / "venv"
    @property
    def apps(self) -> Path: return self.data / "app"
    @property
    def current(self) -> Path: return self.apps / "current"
    @property
    def models(self) -> Path: return self.data / "models"
    @property
    def llama(self) -> Path: return self.data / "runtime" / "llama.cpp"
    @property
    def imports(self) -> Path: return self.data / "imports"
    @property
    def pstate(self) -> Path: return self.data / "publisher-state"
    @property
    def run(self) -> Path: return self.data / "run"
    @property
    def logs(self) -> Path: return self.state / "logs"
    @property
    def approvers(self) -> Path: return self.config / "approvers.json"
    @property
    def approver_home(self) -> Path: return self.config / "approver"
    @property
    def install_stamp(self) -> Path: return self.state / "install.json"

    def all_dirs(self) -> list[Path]:
        return [self.config, self.approver_home, self.data, self.apps, self.models, self.imports, self.pstate, self.run, self.state, self.logs, self.cache]

    def ensure(self):
        for d in self.all_dirs():
            d.mkdir(parents=True, exist_ok=True, mode=0o700)
            st = os.lstat(d)
            if stat.S_ISLNK(st.st_mode) or st.st_uid != os.geteuid(): raise RuntimeError(f"{d} must be a real directory owned by you")
            if st.st_mode & 0o077: os.chmod(d, 0o700)                       # private to this user, always

    def runtime_dir(self) -> Path:
        """The currently installed read-only runtime (resolved), or raises FileNotFoundError."""
        p = self.current.resolve(strict=True)
        if self.apps.resolve() not in p.parents: raise FileNotFoundError("current runtime points outside the application directory")
        return p

    def installed(self) -> bool:
        try: self.runtime_dir(); return (self.venv / "bin" / "python").exists()
        except (OSError, RuntimeError): return False

    def forbidden_for_projects(self) -> tuple[str, ...]:
        return tuple(str(p) for p in (self.config, self.data, self.state, self.cache))

    def selected_model_name(self) -> str | None:
        """Name of the model chosen in `./interllm models select`, only if its file really exists in the private models directory."""
        import json, re
        try:
            ident = json.loads((self.data / "model-selection.json").read_text())["id"]
            if ident.startswith("local:"): fname = ident[6:]
            else: fname = json.loads((Path(__file__).resolve().parents[2] / "scripts/model/models.json").read_text())["models"][ident]["file"]
        except (OSError, ValueError, KeyError): return None
        if not re.fullmatch(r"[A-Za-z0-9._-]{1,80}\.gguf", fname) or not (self.models / fname).is_file(): return None
        return fname[:-5]

    def service_env(self, *, api_port: int = 8100, sandbox: bool = True) -> dict[str, str]:
        """The COMPLETE environment of the services (nothing is inherited from your shell except what is listed)."""
        e = {"PATH": "/usr/bin:/bin", "HOME": str(self.data), "LANG": "C.UTF-8",
             "AGENT_DATA_DIR": str(self.data), "AGENT_IMPORT_DIR": str(self.imports), "AGENT_COOKIE_SECURE": "0", "AGENT_ALLOWED_HOSTS": f"127.0.0.1,localhost,[::1]",
             "AGENT_PUBLISHER_SOCKET": str(self.run / "publisher.sock"), "AGENT_PUBLISHER_UID": str(os.getuid()), "AGENT_PUBLISHER_KEY_FILE": str(self.config / "channel.key"),
             "PUBLISHER_STATE": str(self.pstate), "PUBLISHER_KEY": str(self.config / "channel.key"), "PUBLISHER_SOCKET": str(self.run / "publisher.sock"), "PUBLISHER_API_UID": str(os.getuid()),
             "PUBLISHER_APPROVERS": str(self.approvers), "PUBLISHER_TRUSTED_UIDS": str(os.getuid()), "INTERLLM_APPROVER_HOME": str(self.approver_home),
             "INTERLLM_STATE_DIR": str(self.state), "INTERLLM_CACHE_DIR": str(self.cache), "INTERLLM_CONFIG_DIR": str(self.config), "INTERLLM_RUNTIME_DIR": str(self.data / "app")}
        name = self.selected_model_name()
        if name: e["AGENT_MODEL_NAME"] = name
        if sandbox: e["AGENT_MODEL_ENDPOINT"] = "unix://" + str(self.data / "model-run" / "model.sock")
        else: e["AGENT_MODEL_ENDPOINT"] = "http://127.0.0.1:8089"
        return e

    def read_config(self) -> dict:
        try: return json.loads((self.config / "config.json").read_text())
        except (OSError, ValueError): return {}

    def write_config(self, cfg: dict):
        tmp = self.config / "config.json.tmp"; fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "w") as f: json.dump(cfg, f, indent=1, sort_keys=True)
        os.replace(tmp, self.config / "config.json")

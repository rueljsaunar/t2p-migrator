"""Runtime settings. Replaces Tosca configuration parameters ({CP[name]}).

Resolution order for settings.cp(name):
  1. environment variable TOSCA_CP_<NAME> (upper-cased, non-alphanumerics -> _)
  2. config/local.json   (git-ignored, for secrets and local overrides)
  3. config/config.json  (migrated from Tosca configuration parameters)
"""
import json
import os
import re
from pathlib import Path

_DIR = Path(__file__).parent


def _load(name: str) -> dict:
    p = _DIR / name
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}


class Settings:
    def __init__(self):
        self._cfg = {**_load("config.json"), **_load("local.json")}
        self.base_url = os.getenv("BASE_URL") or self._cfg.get("BaseUrl") or self._cfg.get("base_url")
        self.default_timeout_ms = int(os.getenv("DEFAULT_TIMEOUT_MS", "15000"))
        self.wait_on_timeout_ms = int(os.getenv("WAIT_ON_TIMEOUT_MS", "30000"))
        self.viewport = {"width": 1440, "height": 900}
        self.initial_buffers: dict = self._cfg.get("_initial_buffers", {})

    def cp(self, name: str) -> str:
        env = "TOSCA_CP_" + re.sub(r"[^0-9A-Za-z]+", "_", name).upper()
        if env in os.environ:
            return os.environ[env]
        if name in self._cfg:
            return str(self._cfg[name])
        raise KeyError(f"Configuration parameter '{name}' not set (env {env} or config/*.json)")


settings = Settings()

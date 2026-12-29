import importlib
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


@pytest.fixture
def start_instance(tmp_path, monkeypatch):
    """Load a fresh copy of the app, configured as one instance under tmp_path."""
    def start(name="learner", **env):
        for key in ("PROVIDERS", "GUEST", "BACKUP_DIR", "PUBLIC_URL"):
            monkeypatch.delenv(f"KAIWA_{key}", raising=False)
        monkeypatch.setenv("KAIWA_DATA_DIR", str(tmp_path / name))
        monkeypatch.setenv("KAIWA_OLLAMA_URL", "http://127.0.0.1:9")  # never reach a real Ollama
        for key, value in env.items():
            monkeypatch.setenv(key, value)
        # server.config reads the environment at import time
        for mod in [m for m in sys.modules if m == "server" or m.startswith("server.")]:
            monkeypatch.delitem(sys.modules, mod)
        return TestClient(importlib.import_module("server.main").app)
    return start

import importlib
import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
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


class FakeOllama:
    """Stands in for a learner's AI: records what Kaiwa asks and replies with `reply`."""

    def __init__(self):
        self.reply = {}      # a dict is sent as JSON; anything else as plain text
        self.requests = []
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def _send(self, body):
                data = json.dumps(body).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self):
                self._send({"models": [{"name": "fake"}]})

            def do_POST(self):
                request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                fake.requests.append(request)
                reply = fake.reply(request) if callable(fake.reply) else fake.reply
                if isinstance(reply, dict):
                    reply = json.dumps(reply)
                self._send({"message": {"content": reply}, "done": True})

            def log_message(self, *args):
                pass

        self._server = HTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self._server.server_port}"
        threading.Thread(target=self._server.serve_forever, daemon=True).start()

    @property
    def last_prompt(self):
        return "\n".join(m["content"] for m in self.requests[-1]["messages"])

    def close(self):
        self._server.shutdown()
        self._server.server_close()


@pytest.fixture
def ai():
    fake = FakeOllama()
    yield fake
    fake.close()


@pytest.fixture
def jmdict(tmp_path):
    """Give an instance a small JMdict; the real one is a download CI doesn't have."""
    def word(kanji, kana, gloss, *pos):
        return {"kanji": [{"text": kanji, "common": True}], "kana": [{"text": kana, "common": True}],
                "sense": [{"gloss": [{"text": gloss}], "partOfSpeech": pos}]}

    words = [word("寿司", "すし", "sushi", "n"), word("食べる", "たべる", "to eat", "v1"),
             word("辛い", "からい", "spicy", "adj-i"), word("辛い", "つらい", "painful", "adj-i"),
             word("飲む", "のむ", "to drink", "v5m", "vt")]
    words += [word(f"魚{n}", f"さかな{n}", f"fish number {n}", "n") for n in range(12)]

    def install():
        (tmp_path / "models").mkdir(exist_ok=True)
        (tmp_path / "data").mkdir(exist_ok=True)
        (tmp_path / "models" / "jmdict-eng-test.json").write_text(json.dumps({"words": words}))
        dictionary = sys.modules["server.dictionary"]
        dictionary.ROOT = str(tmp_path)
        dictionary.DB = str(tmp_path / "data" / "jmdict.db")
    return install

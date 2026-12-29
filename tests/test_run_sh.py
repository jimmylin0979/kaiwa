"""run.sh must not disturb other services on the machine. External commands are stubbed."""
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(sys.platform != "linux", reason="run.sh guards are tested on Linux")
RUN_SH = Path(__file__).resolve().parent.parent / "run.sh"


def serving(target):
    return json.dumps({"TCP": {"443": {"HTTPS": True}},
                       "Web": {"host.ts.net:443": {"Handlers": {"/": {"Proxy": target}}}}})


@pytest.fixture
def run(tmp_path):
    def _run(serve_status="{}", services=""):
        bin_dir, log = tmp_path / "bin", tmp_path / "calls.log"
        bin_dir.mkdir()
        (tmp_path / ".venv" / "bin").mkdir(parents=True)
        shutil.copy(RUN_SH, tmp_path / "run.sh")
        (tmp_path / "serve.json").write_text(serve_status)
        (tmp_path / "services").write_text(services)

        def stub(path, body):
            path.write_text(f'#!/bin/bash\necho "{path.name} $*" >> "{log}"\n{body}\n')
            path.chmod(0o755)

        stub(bin_dir / "curl", "exit 0")  # Ollama and the voice engines look like they're running
        stub(bin_dir / "xdg-open", "exit 0")
        stub(bin_dir / "sleep", "exit 0")
        stub(bin_dir / "systemctl", f'cat "{tmp_path}/services"')
        stub(bin_dir / "tailscale", f'''case "$*" in
  "serve status --json") cat "{tmp_path}/serve.json" ;;
  "status --json") echo '{{"Self": {{"DNSName": "host.ts.net."}}}}' ;;
esac''')
        stub(tmp_path / ".venv" / "bin" / "python", "exit 0")
        env = {"PATH": f"{bin_dir}:{os.environ['PATH']}", "HOME": str(tmp_path)}
        r = subprocess.run(["bash", str(tmp_path / "run.sh")], env=env, text=True,
                           capture_output=True, timeout=30)
        calls = log.read_text()
        return r, "tailscale serve --bg" in calls, "python -m uvicorn" in calls
    return _run


@pytest.mark.parametrize("status", ["{}", "null", serving("http://127.0.0.1:8130")])
def test_publishes_when_443_is_free_or_already_kaiwa(run, status):
    r, published, started = run(status)
    assert (r.returncode, published, started) == (0, True, True)
    assert "phone link: https://host.ts.net" in r.stdout


@pytest.mark.parametrize("status", [
    serving("http://127.0.0.1:5173"),
    serving("http://127.0.0.1:18130"),  # ends with the same digits, but isn't Kaiwa
    json.dumps({"TCP": {"443": {"TCPForward": "127.0.0.1:22"}}}),
    "not json",
])
def test_leaves_443_alone_when_taken_or_unknown(run, status):
    r, published, started = run(status)
    assert (r.returncode, published, started) == (0, False, True)
    assert "no phone link" in r.stdout


def test_refuses_to_start_next_to_hosted_instances(run):
    r, published, started = run(services="kaiwa@owner.service loaded active running\n")
    assert (r.returncode, published, started) == (1, False, False)
    assert "deploy/README.md" in r.stdout

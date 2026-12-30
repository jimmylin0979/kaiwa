"""deploy/update.sh must never leave learners on unfinished code or without a copy of their data.

git and SQLite are real; systemctl, curl and pip are stubbed.
"""
import os
import shutil
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(sys.platform != "linux", reason="instances are hosted on Linux")
UPDATE_SH = Path(__file__).resolve().parent.parent / "deploy" / "update.sh"


class Host:
    """A computer hosting an owner and a guest instance from a checkout of `origin`."""

    def __init__(self, tmp_path):
        self.home, self.repo = tmp_path / "home", tmp_path / "live"
        self.bin, self.log = tmp_path / "bin", tmp_path / "calls.log"
        self.bin.mkdir()
        self.log.touch()
        (self.home / ".config" / "kaiwa").mkdir(parents=True)
        self.env = {"PATH": f"{self.bin}:{os.environ['PATH']}", "HOME": str(self.home),
                    "GIT_CONFIG_NOSYSTEM": "1", "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.com",
                    "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.com"}

        self.dev = tmp_path / "dev"  # where merged work comes from
        origin = tmp_path / "origin.git"
        self.git(tmp_path, "init", "-q", "--bare", "-b", "main", str(origin))
        self.git(tmp_path, "init", "-q", "-b", "main", str(self.dev))
        self.git(self.dev, "remote", "add", "origin", str(origin))
        (self.dev / "deploy").mkdir()
        shutil.copy(UPDATE_SH, self.dev / "deploy" / "update.sh")
        (self.dev / ".gitignore").write_text(".venv/\n")
        (self.dev / "requirements.txt").touch()
        self.merge("first")
        self.git(tmp_path, "clone", "-q", str(origin), str(self.repo))

        self.stub(self.bin / "systemctl", f'''case "$*" in
  *is-enabled*) [ ! -e "{tmp_path}/disabled-${{*: -1}}" ] ;;
  *WorkingDirectory*) echo "{self.repo}" ;;
esac''')
        self.stub(self.bin / "curl", f'for p in $(cat "{tmp_path}/down" 2>/dev/null); do [[ "$*" != *$p* ]] || exit 7; done')
        self.stub(self.bin / "sleep", "exit 0")
        (self.repo / ".venv" / "bin").mkdir(parents=True)
        self.stub(self.repo / ".venv" / "bin" / "python",
                  f'[ "$1 $2" = "-m pip" ] || exec "{sys.executable}" "$@"\n[ ! -e "{tmp_path}/pip-fails" ]')
        self.tmp = tmp_path
        # "a_guest" sorts before "owner", so the order can't come from the names
        self.add_instance("a_guest", 9002, guest=1)
        self.add_instance("owner", 9001, guest=0)

    def git(self, cwd, *args):
        return subprocess.run(["git", *args], cwd=cwd, env=self.env, check=True, text=True,
                              capture_output=True).stdout.strip()

    def stub(self, path, body):
        path.write_text(f'#!/bin/bash\necho "{path.name} $*" >> "{self.log}"\n{body}\n')
        path.chmod(0o755)

    def merge(self, text):
        (self.dev / "app.txt").write_text(text)
        self.git(self.dev, "add", "-A")
        self.git(self.dev, "commit", "-q", "-m", text)
        self.git(self.dev, "push", "-q", "origin", "main")

    def data(self, name):
        return self.home / ".local" / "share" / "kaiwa" / name

    def add_instance(self, name, port, guest):
        self.data(name).mkdir(parents=True)
        (self.home / ".config" / "kaiwa" / f"{name}.env").write_text(
            f"KAIWA_PORT={port}\nKAIWA_DATA_DIR={self.data(name)}\nKAIWA_GUEST={guest}\n")
        db = sqlite3.connect(self.data(name) / "kaiwa.db")
        db.execute("CREATE TABLE notes (text)")
        db.execute("INSERT INTO notes VALUES (?)", (f"{name}'s history",))
        db.commit()
        db.close()

    def update(self, script=None):
        return subprocess.run(["bash", str(script or self.repo / "deploy" / "update.sh")], env=self.env,
                              text=True, capture_output=True, timeout=60)

    @property
    def restarted(self):
        return [line.split("kaiwa@")[1].removesuffix(".service")
                for line in self.log.read_text().splitlines() if " restart " in line]

    @property
    def version(self):
        return (self.repo / "app.txt").read_text()

    def snapshots(self, name):
        return sorted((self.data(name) / "before-update").glob("*.db"))


@pytest.fixture
def host(tmp_path):
    return Host(tmp_path)


def test_updates_the_owner_first_then_guests(host):
    host.merge("second")
    r = host.update()
    assert r.returncode == 0, r.stdout + r.stderr
    assert host.version == "second"
    assert host.restarted == ["owner", "a_guest"]
    assert host.git(host.repo, "rev-parse", "--short", "HEAD") in r.stdout


def test_checks_the_page_and_the_dictionary_of_each_instance(host):
    host.update()
    checks = [line for line in host.log.read_text().splitlines() if line.startswith("curl")]
    for port in (9001, 9002):
        assert any(line.endswith(f"127.0.0.1:{port}/") for line in checks)
        assert any(f"127.0.0.1:{port}/api/dictionary?q=" in line for line in checks)


def test_can_be_run_again_when_nothing_is_new(host):
    assert host.update().returncode == 0
    assert host.update().returncode == 0
    assert host.restarted == ["owner", "a_guest"] * 2


def test_keeps_a_private_copy_of_each_learners_data(host):
    host.update()
    for name in ("owner", "a_guest"):
        [copy] = host.snapshots(name)
        assert sqlite3.connect(copy).execute("SELECT text FROM notes").fetchall() == [(f"{name}'s history",)]
        assert copy.stat().st_mode & 0o077 == 0


def test_the_copy_includes_changes_a_running_instance_has_not_merged_yet(host):
    db = sqlite3.connect(host.data("owner") / "kaiwa.db")
    db.execute("PRAGMA journal_mode=WAL")
    db.execute("INSERT INTO notes VALUES ('just now')")
    db.commit()  # still only in the -wal file while this connection is open
    host.update()
    db.close()
    [copy] = host.snapshots("owner")
    assert ("just now",) in sqlite3.connect(copy).execute("SELECT text FROM notes").fetchall()


def test_keeps_only_the_newest_five_copies(host):
    folder = host.data("owner") / "before-update"
    folder.mkdir()
    for n in range(1, 7):
        (folder / f"kaiwa-2020010{n}-000000.db").touch()
    host.update()
    names = [p.name for p in host.snapshots("owner")]
    assert len(names) == 5
    assert names[0] == "kaiwa-20200103-000000.db"


def refuses(host, reason, script=None):
    r = host.update(script)
    assert r.returncode == 1
    assert reason in r.stdout + r.stderr
    assert host.restarted == []
    assert host.snapshots("owner") == []


def test_refuses_on_another_branch(host):
    host.merge("second")
    host.git(host.repo, "checkout", "-q", "-b", "feat/unfinished")
    refuses(host, "feat/unfinished")
    assert host.version == "first"


@pytest.mark.parametrize("file", ["app.txt", "new.txt"])
def test_refuses_with_uncommitted_or_untracked_files(host, file):
    host.merge("second")
    (host.repo / file).write_text("half done")
    refuses(host, file)
    assert (host.repo / file).read_text() == "half done"


def test_refuses_when_main_has_commits_github_does_not(host):
    host.git(host.repo, "commit", "-q", "--allow-empty", "-m", "unreviewed")
    refuses(host, "origin/main")


def test_refuses_in_a_checkout_the_instances_do_not_run_from(host):
    refuses(host, str(host.repo), script=host.dev / "deploy" / "update.sh")


def test_refuses_when_no_instance_is_enabled(host):
    for name in ("owner", "a_guest"):
        (host.tmp / f"disabled-kaiwa@{name}.service").touch()
    refuses(host, "No enabled")


def test_does_not_restart_when_dependencies_fail_to_install(host):
    (host.tmp / "pip-fails").touch()
    assert host.update().returncode != 0
    assert host.restarted == []


def test_leaves_disabled_instances_alone(host):
    (host.tmp / "disabled-kaiwa@a_guest.service").touch()
    assert host.update().returncode == 0
    assert host.restarted == ["owner"]
    assert host.snapshots("a_guest") == []


@pytest.mark.parametrize("broken", ["9001/", "9001/api/dictionary"])
def test_stops_at_the_first_instance_that_does_not_answer(host, broken):
    (host.tmp / "down").write_text(broken)
    r = host.update()
    assert r.returncode == 1
    assert host.restarted == ["owner"]  # the guest keeps running
    output = r.stdout + r.stderr
    assert "journalctl --user -u kaiwa@owner" in output
    assert str(host.snapshots("owner")[0]) in output

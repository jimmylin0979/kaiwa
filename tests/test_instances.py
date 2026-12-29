"""Behaviour that keeps instances apart and guests limited."""
import pytest

GUEST = {"KAIWA_GUEST": "1", "KAIWA_PROVIDERS": "claude_cli"}


def active_provider(client):
    return client.get("/api/providers").json()["active"]


def test_instances_do_not_share_data(start_instance):
    alice, bob = start_instance("alice"), start_instance("bob")
    alice.put("/api/profile", json={"name": "Alice"})
    alice.post("/api/settings", json={"speed": 1.4})

    assert alice.get("/api/profile").json()["name"] == "Alice"
    assert bob.get("/api/profile").json()["name"] == ""
    assert bob.get("/api/profile").json()["settings"]["speed"] == 1.0


def test_all_providers_are_available_by_default(start_instance):
    client = start_instance()
    ids = [p["id"] for p in client.get("/api/providers").json()["providers"]]
    assert ids == ["ollama", "gemini", "openai", "anthropic", "claude_cli"]
    assert active_provider(client) == "ollama"


def test_unknown_provider_allowlist_stops_startup(start_instance):
    with pytest.raises(RuntimeError, match="KAIWA_PROVIDERS"):
        start_instance(KAIWA_PROVIDERS="typo")


def test_claude_cli_cannot_be_tested_when_not_allowed(start_instance):
    client = start_instance(KAIWA_PROVIDERS="ollama")
    assert client.post("/api/setup/claude_test").json()["ok"] is False
    assert client.get("/api/health").json()["claude_cli"] is False


def test_guest_cannot_download_models(start_instance):
    r = start_instance(**GUEST).post("/api/setup/pull", json={"model": "x"})
    assert r.status_code == 403


def test_saved_settings_cannot_bypass_guest_limits(start_instance, tmp_path):
    guest = start_instance("guest", **GUEST)
    guest.post("/api/settings", json={"provider": "ollama", "backup_dir": str(tmp_path / "evil")})

    assert active_provider(guest) == "claude_cli"
    assert guest.post("/api/backup/now").json()["ok"] is True
    assert list((tmp_path / "guest" / "backups").glob("kaiwa-*.db"))
    assert not (tmp_path / "evil").exists()


def test_imported_database_cannot_bypass_guest_limits(start_instance, tmp_path):
    other = start_instance("other")
    other.put("/api/profile", json={"name": "Imported"})
    other.post("/api/settings", json={"provider": "ollama", "backup_dir": str(tmp_path / "evil")})
    exported = other.get("/api/backup/export").content

    guest = start_instance("guest", **GUEST)
    assert guest.post("/api/backup/import", files={"file": exported}).json() == {"ok": True}

    assert guest.get("/api/profile").json()["name"] == "Imported"  # the import did happen
    assert active_provider(guest) == "claude_cli"
    assert guest.get("/api/backup/status").json()["dir"] == str(tmp_path / "guest" / "backups")

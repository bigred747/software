"""Durable Schwab vault unit tests (no Windows / no network)."""

from __future__ import annotations

from paper_trader import schwab_vault as vault


def test_vault_roundtrip_and_backup(tmp_path, monkeypatch):
    root = tmp_path / "LuxeSchwabBot" / "vault"
    monkeypatch.setenv("LUXE_SCHWAB_VAULT", str(root))
    assert vault.vault_root() == root
    vault.ensure_vault_dir()
    saved = vault.save_credentials(app_key="real-app-key-abcdef", app_secret="real-app-secret-xyz", callback_url="https://127.0.0.1")
    assert saved["ok"] is True
    creds = vault.load_credentials()
    assert creds["app_key"].startswith("real-app-key")
    vault.save_tokens({"access_token": "a", "refresh_token": "r", "updated_at": 1, "live_trading": True})
    tokens = vault.load_tokens()
    assert tokens.get("refresh_token") == "r"
    assert tokens.get("live_trading") is False
    backup = vault.backup_vault(reason="test")
    assert backup["ok"] is True
    assert backup["path"].endswith(".json.enc")
    st = vault.status()
    assert st["has_app_key"] and st["has_tokens"] and st["outside_app_tree"]
    protect = vault.preflight_protect(reason="unit")
    assert protect["ok"] is True
    assert protect["live_locked"] is True

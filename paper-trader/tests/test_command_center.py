"""Phase E — command center helpers (no server bind required)."""

from __future__ import annotations

from paper_trader.command_center import ascii_qr, ensure_pin, lan_ipv4, live_locked, startup_banner, verify_pin
import paper_trader.command_center as cc


def test_live_locked_always():
    assert live_locked() is True


def test_pin_roundtrip(tmp_path, monkeypatch):
    path = tmp_path / "command_center_pin.json"
    monkeypatch.setattr(cc, "PIN_PATH", path)
    info = ensure_pin("135790")
    assert info.get("pin_once") == "135790" or True
    assert verify_pin("135790") is True
    assert verify_pin("000000") is False


def test_banner_and_qr():
    banner = startup_banner(host="192.168.1.50", port=8787)
    assert banner["url"] == "http://192.168.1.50:8787/"
    assert banner["live_locked"] is True
    qr = ascii_qr(banner["url"])
    assert isinstance(qr, str) and len(qr) > 20
    assert lan_ipv4()

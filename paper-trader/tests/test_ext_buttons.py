import http.client
import threading
from unittest import mock

import pytest

from paper_trader import ext_buttons, quotes, server, sync
from paper_trader.samples import load_symbol

HOOK = "https://discord.com/api/webhooks/123/abc_DEF-9"


def call(body):
    return ext_buttons.handle(None, "POST", ext_buttons.ROUTE, {}, body)


def test_webhook_relay_sends_to_discord():
    with mock.patch.object(ext_buttons, "_send", return_value=204) as send:
        assert call({"url": HOOK, "content": "ping"})["ok"] is True
    send.assert_called_once_with(HOOK, "ping")


@pytest.mark.parametrize("url", [
    "http://127.0.0.1:8765/api/paper/reset",
    "https://discord.com.evil.test/api/webhooks/1/a",
    "https://discord.com@evil.test/api/webhooks/1/a",
    "http://discord.com/api/webhooks/1/a",
])
def test_webhook_relay_refuses_other_hosts(url):
    with mock.patch.object(ext_buttons, "_send") as send:
        assert call({"url": url, "content": "ping"})["ok"] is False
    send.assert_not_called()


def test_webhook_relay_reports_network_failure():
    with mock.patch.object(ext_buttons, "_send", side_effect=OSError("down")):
        assert call({"url": HOOK, "content": "ping"})["ok"] is False


def test_other_routes_pass_through():
    assert ext_buttons.handle(None, "GET", "/api/other", {}, {}) is None


def test_server_routes(tmp_path, monkeypatch):
    monkeypatch.setattr(quotes, "load_bars", lambda symbol, refresh=False: load_symbol(symbol))
    monkeypatch.setattr(sync, "push_book", lambda book, folder=None: {"ok": True})
    desk = server.create_server(tmp_path / "paper_state.json", 0)
    threading.Thread(target=desk.serve_forever, daemon=True).start()
    conn = http.client.HTTPConnection("127.0.0.1", desk.server_address[1], timeout=20)
    try:
        conn.request("POST", "/api/paper/sync/push", body="{}", headers={"Content-Type": "application/json"})
        assert conn.getresponse().read()
        conn.request("GET", "/quant.worker.js")
        response = conn.getresponse()
        assert response.status == 200
        assert b"self.onmessage" in response.read()
    finally:
        conn.close()
        desk.shutdown()
        desk.server_close()

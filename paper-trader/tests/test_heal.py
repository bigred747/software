import json
import shutil
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from unittest import mock

import pytest

from paper_trader import ext_heal, guard, heal_core, watchdog_core
from paper_trader.heal_common import ROOT, read_signals, step

CSS = "body {\n  color: red;\n}\n"


@pytest.fixture(autouse=True)
def no_key(monkeypatch):
    for name in ("HEALER_API_KEY", "HEALER_API_URL", "HEALER_MODEL"):
        monkeypatch.delenv(name, raising=False)


@pytest.fixture
def root(tmp_path):
    (tmp_path / "web").mkdir()
    (tmp_path / "web" / "app.css").write_text(CSS)
    return tmp_path


def proposal(healer):
    answer = {"summary": "blue", "edits": [{"find": "red", "replace": "blue"}]}
    with mock.patch.object(heal_core, "ask_llm", return_value=answer):
        return healer.propose({}, "color", "web/app.css", "user")


def test_reset_only_disposable_state(root):
    (root / "scan_state.json").write_text("{bad")
    (root / "breaker.json").write_text("{bad")
    steps = heal_core.Healer(root).repair()
    assert not (root / "scan_state.json").exists()
    assert (root / "breaker.json").read_text() == "{bad"
    assert len(list((root / "backups").glob("scan_state.json.*.bak"))) == 1
    assert any(s["status"] == "fail" and "breaker.json" in s["name"] for s in steps)


@pytest.mark.parametrize("target", ["paper_trader/server.py", "paper_trader/risk_manager.py", "web/app.js",
                                    "web/live.js", "paper_trader/ext_ai.py", "web/../paper_trader/guard.py"])
def test_protected_targets(root, target):
    with pytest.raises(ValueError):
        heal_core.Healer(root).fix("x", target=target)
    assert heal_core.pick_target(f'Traceback (most recent call last):\n  File "{target}", line 1\nValueError: layout') is None


@pytest.mark.parametrize("code", ["fetch('/api/paper/trade')", "placeOrder()", "root.x = 1", "window.y = 2",
                                  "a['con' + 'structor']", "localStorage.clear()"])
def test_blocked_js(code):
    old = "const a = 1;\n"
    with pytest.raises(ValueError):
        heal_core.validate_patch("web/study.js", old, old + code + "\n")


def test_allowed_js():
    old = "const a = 1;\n"
    heal_core.validate_patch("web/study.js", old, old + "const b = Math.max(a, 2);\n")


def test_watchdog_only_proposes(root, monkeypatch):
    monkeypatch.setenv("HEALER_API_KEY", "sk-secret-123")
    healer = heal_core.Healer(root)
    answer = {"summary": "blue", "edits": [{"find": "red", "replace": "blue"}]}
    with mock.patch.object(heal_core, "ask_llm", return_value=answer), mock.patch.object(healer, "diagnose", return_value=[]):
        dog = watchdog_core.Watchdog(root, healer=healer)
        dog.do_work("heal", "wrong color")
    assert (root / "web" / "app.css").read_text() == CSS
    assert len(healer.public_proposals()) == 1
    assert "content" not in healer.public_proposals()[0]


def test_apply_needs_approval_and_backs_up(root):
    healer = heal_core.Healer(root)
    item = proposal(healer)
    with pytest.raises(ValueError):
        healer.approve(item["id"], item["digest"], False)
    with pytest.raises(ValueError):
        healer.approve(item["id"], "other", True)
    with mock.patch.object(healer, "verify", return_value=[step("ok", "t")]):
        assert healer.approve(item["id"], item["digest"], True)["ok"]
    assert "blue" in (root / "web" / "app.css").read_text()
    assert next((root / "backups").glob("web__app.css.*.bak")).read_text() == CSS


def test_rollback(root):
    healer = heal_core.Healer(root)
    item = proposal(healer)
    with mock.patch.object(healer, "verify", return_value=[step("fail", "t")]):
        result = healer.approve(item["id"], item["digest"], True)
    assert not result["ok"] and result["steps"][-1]["icon"] == "🔴"
    assert (root / "web" / "app.css").read_text() == CSS


def test_llm_http_and_key_hidden(root, monkeypatch):
    seen = {}

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            seen["auth"] = self.headers["Authorization"]
            seen["body"] = self.rfile.read(int(self.headers["Content-Length"])).decode()
            if seen.get("fail"):
                self.send_response(401)
                self.end_headers()
                self.wfile.write(b"bad key sk-secret-123")
                return
            content = json.dumps({"summary": "s", "edits": [{"find": "red", "replace": "blue"}]})
            self.send_response(200)
            self.end_headers()
            self.wfile.write(json.dumps({"choices": [{"message": {"content": content}}]}).encode())

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setenv("HEALER_API_KEY", "sk-secret-123")
    monkeypatch.setenv("HEALER_API_URL", f"http://127.0.0.1:{server.server_port}/v1")
    healer = heal_core.Healer(root)
    try:
        with mock.patch.object(healer, "diagnose", return_value=[]):
            assert healer.fix("color sk-secret-123")["proposal"]
            assert seen["auth"] == "Bearer sk-secret-123" and "sk-secret-123" not in seen["body"]
            seen["fail"] = True
            assert "sk-secret-123" not in json.dumps(healer.fix("color"))
    finally:
        server.shutdown()
    assert "sk-secret-123" not in "".join(read_signals(root))
    monkeypatch.setenv("HEALER_API_URL", "http://example.com/v1")
    with pytest.raises(ValueError):
        heal_core.llm_config()


def test_vbs_guard(tmp_path):
    target = tmp_path / "start_silent.vbs"
    shutil.copy(ROOT / "start_silent.vbs", target)
    assert guard.foreign_scripts_status(tmp_path)["ok"]
    target.write_bytes(target.read_bytes().replace(b"\r\n", b"\n"))
    assert guard.foreign_scripts_status(tmp_path)["ok"]
    target.write_bytes(target.read_bytes() + b"MsgBox 1\n")
    assert not guard.foreign_scripts_status(tmp_path)["ok"]


def test_launchers_clean():
    from paper_trader.server import LAUNCHER_BLOCKED, LOUD_CALLS

    bat = (ROOT / "run_watchdog.bat").read_text().lower()
    assert not [w for w in LAUNCHER_BLOCKED if w in bat]
    for name in ("heal_common", "heal_core", "smoke_checks", "watchdog_core", "ext_heal"):
        text = (ROOT / "paper_trader" / f"{name}.py").read_text(encoding="utf-8")
        assert not [w for w in LOUD_CALLS if w in text]


class FakeProc:
    pid = 1

    def __init__(self):
        self.returncode = None

    def poll(self):
        return self.returncode

    def wait(self, timeout=None):
        self.returncode = 0


def make_dog(root):
    now = [1_000_000.0]
    healer = mock.Mock()
    healer.fix.return_value = {"steps": [], "proposal": None}
    return watchdog_core.Watchdog(root, healer=healer, clock=lambda: now[0]), now


def test_no_duplicate_and_restart_limit(root):
    dog, _ = make_dog(root)
    with mock.patch.object(watchdog_core.subprocess, "Popen", side_effect=lambda *a, **k: FakeProc()) as popen:
        with mock.patch.object(watchdog_core, "probe", return_value="up"):
            dog.check_process()
        assert popen.call_count == 0
        with mock.patch.object(watchdog_core, "probe", return_value="down"):
            for _ in range(6):
                dog.check_process()
                if dog.proc:
                    dog.proc.returncode = 1
        assert popen.call_count == 3 and dog.mode == "gave_up"


def test_ram_restart_cooldown(root):
    dog, now = make_dog(root)
    with mock.patch.object(watchdog_core.subprocess, "Popen", side_effect=lambda *a, **k: FakeProc()) as popen, \
            mock.patch.object(watchdog_core, "memory_percent", return_value=90.0):
        dog.start()
        with mock.patch.object(watchdog_core, "probe", return_value="up"):
            dog.check_process()
            now[0] += 30
            dog.check_process()
    assert popen.call_count == 2


def test_traceback_limit(root):
    dog, _ = make_dog(root)
    dog.submit = dog.do_work
    dog.errors.parent.mkdir()
    for i in range(5):
        with dog.errors.open("a") as log:
            log.write(f'Traceback (most recent call last):\n  File "x.py", line 3, in f\n    f()\nValueError: bad {i}\n')
        dog.check_errors()
    assert dog.healer.fix.call_count == 3
    assert dog.healer.fix.call_args[0][1] == "watchdog"


def test_routes(root):
    desk = mock.Mock(state_path=root / "paper_state.json")
    assert ext_heal.handle(desk, "GET", "/api/other", {}, {}) is None
    assert "signals" in ext_heal.handle(desk, "GET", "/api/heal/status", {}, {})
    with pytest.raises(ValueError):
        ext_heal.handle(desk, "POST", "/api/heal/approve", {}, {"id": "x"})
    with pytest.raises(ValueError):
        ext_heal.handle(desk, "POST", "/api/heal/fix", {}, {"text": ""})

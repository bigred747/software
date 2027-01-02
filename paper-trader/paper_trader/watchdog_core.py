"""24/7 watchdog: keeps the computer awake, restarts the desk it started, and feeds errors to the healer.

Only deterministic repairs run automatically. AI patches become proposals for the user.
"""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import json
import os
import re
import secrets
import socket
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path

from paper_trader.heal_common import (
    ROOT, memory_percent, no_window, read_json, signal, write_json,
)

INTERVAL = 30
SMOKE_EVERY = 3600
RAM_LIMIT = 80.0
RAM_COOLDOWN = 1800
MAX_TRIES = 3
TRIES_RESET = 86400
HEALTHY_RESET = 600
HANG_CHECKS = 3
START_GRACE = 90
STOP_WAIT = 15
HEARTBEAT_STALE = 120


def control_dir(root: Path) -> Path:
    return Path(root) / "desk_state"


def watchdog_status(root: Path = ROOT) -> dict:
    data = read_json(control_dir(root) / "watchdog.json", {})
    if not isinstance(data, dict) or not data:
        return {"running": False, "detail": "Watchdog is not running. Start it with run_watchdog.bat"}
    fresh = time.time() - float(data.get("at") or 0) < HEARTBEAT_STALE
    data["running"] = bool(data.get("running")) and fresh
    if not data["running"]:
        data["detail"] = "Watchdog is stopped. Start it with run_watchdog.bat"
    return data


def request_stop(root: Path = ROOT) -> None:
    folder = control_dir(root)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "watchdog.stop").write_text("stop", encoding="utf-8")


@contextlib.contextmanager
def stay_awake():
    stack = contextlib.ExitStack()
    detail = ""
    try:
        from wakepy import keep

        mode = stack.enter_context(keep.running())
        if getattr(mode, "active", True) is False:
            raise RuntimeError("wakepy inactive")
        detail = "wakepy"
    except Exception:
        stack.close()
    if not detail:
        from paper_trader import keep_awake

        result = keep_awake.enable()
        detail = "Windows keep-awake" if result.get("active") else str(result.get("detail"))
        stack.callback(keep_awake.disable)
    try:
        yield detail
    finally:
        stack.close()


def probe(port: int) -> str:
    """'up' for a desk, 'down' when nothing listens, 'busy' when something listens but does not answer."""
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(f"http://127.0.0.1:{port}/api/health", timeout=5) as response:
            data = json.loads(response.read(10_000))
        if isinstance(data, dict) and data.get("ok") and data.get("version"):
            return "up"
        return "busy"
    except Exception:
        pass
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=3):
            return "busy"
    except OSError:
        return "down"


def split_tracebacks(text: str) -> list[str]:
    blocks = []
    for chunk in re.split(r"(?=Traceback \(most recent call last\):)", text)[1:]:
        lines = []
        for index, line in enumerate(chunk.splitlines()):
            if index and line and not line[0].isspace():
                lines.append(line)
                break
            if index and not line.strip():
                break
            lines.append(line)
        blocks.append("\n".join(lines))
    return blocks


def error_key(block: str) -> str:
    lines = block.strip().splitlines() or [""]
    frames = [line.strip() for line in lines if line.strip().startswith("File ")]
    last = re.sub(r"0x[0-9a-fA-F]+|\d+", "#", lines[-1])
    return hashlib.sha256(((frames[-1] if frames else "") + last).encode("utf-8")).hexdigest()[:16]


class Watchdog:
    def __init__(self, root: Path = ROOT, port: int = 8765, healer=None, clock=time.time):
        self.root = Path(root)
        self.port = port
        self.clock = clock
        self.folder = control_dir(self.root)
        self.tries_path = self.folder / "watchdog_tries.json"
        self.proc = None
        self.token = ""
        self.started = 0.0
        self.healthy_since = 0.0
        self.misses = 0
        self.last_ram_restart = 0.0
        self.last_smoke = clock() - SMOKE_EVERY + 60  # first run one minute in
        self.mode = ""
        self.awake = ""
        self.worker: threading.Thread | None = None
        self.queue: list[tuple[str, str]] = []
        self.qlock = threading.Lock()
        self.errors = self.root / "logs" / "bot_errors.log"
        self.offset = self.errors.stat().st_size if self.errors.is_file() else 0
        if healer is None:
            from paper_trader.heal_core import Healer

            healer = Healer(self.root)
        self.healer = healer
        tries = read_json(self.tries_path, {})
        self.tries = tries if isinstance(tries, dict) else {}

    def say(self, status: str, message: str) -> None:
        line = signal(self.root, status, message)
        try:
            print(line, flush=True)
        except Exception:
            pass

    def once(self, mode: str, status: str, message: str) -> None:
        if mode != self.mode:
            self.mode = mode
            self.say(status, message)

    def take_try(self, key: str, label: str) -> bool:
        now = self.clock()
        self.tries = {k: v for k, v in self.tries.items() if isinstance(v, dict) and now - v.get("at", 0) < TRIES_RESET}
        row = self.tries.setdefault(key, {"n": 0, "at": now})
        allowed = row["n"] < MAX_TRIES
        if allowed:
            row["n"] += 1
            row["at"] = now
        elif not row.get("told"):
            row["told"] = True
            self.say("fail", f"Gave up after {MAX_TRIES} tries: {label}. Needs your attention")
        write_json(self.tries_path, self.tries)
        return allowed

    # ---- process -------------------------------------------------------
    def command(self) -> list[str]:
        return [sys.executable, str(self.root / "watchdog_service.py"), "--run-desk", self.token, "--port", str(self.port)]

    def start(self) -> None:
        self.token = secrets.token_hex(8)
        env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUNBUFFERED="1")
        out = self.root / "logs" / "desk_output.log"
        out.parent.mkdir(parents=True, exist_ok=True)
        mode = "wb" if out.is_file() and out.stat().st_size > 5_000_000 else "ab"
        with out.open(mode) as handle:
            self.proc = subprocess.Popen(
                self.command(), cwd=str(self.root), env=env, stdin=subprocess.DEVNULL,
                stdout=handle, stderr=subprocess.STDOUT, creationflags=no_window(),
            )
        self.started = self.clock()
        self.healthy_since = 0.0
        self.misses = 0
        self.mode = "starting"
        self.say("ok", f"Started the desk on port {self.port} (pid {self.proc.pid})")

    def stop_child(self) -> None:
        """Ask our own child to shut down cleanly; force it only if it does not."""
        if self.proc is None:
            return
        flag = self.folder / f"desk_stop_{self.token}"
        if self.proc.poll() is None:
            self.folder.mkdir(parents=True, exist_ok=True)
            flag.write_text("stop", encoding="utf-8")
            try:
                self.proc.wait(STOP_WAIT)
            except subprocess.TimeoutExpired:
                self.say("warn", "Desk did not stop cleanly. Forcing our own desk process to end")
                self.proc.terminate()
                try:
                    self.proc.wait(10)
                except subprocess.TimeoutExpired:
                    self.proc.kill()
                    self.proc.wait(10)
        flag.unlink(missing_ok=True)
        self.proc = None

    def check_process(self) -> None:
        now = self.clock()
        health = probe(self.port)
        if self.proc is not None and self.proc.poll() is not None:
            code = self.proc.returncode
            self.proc = None
            if health == "down":
                self.say("fail", f"Desk stopped unexpectedly (exit code {code})")
                self.mode = "crashed"
        if self.proc is None:
            if health == "up":
                self.once("external", "ok", f"A desk is already running on port {self.port}. Watching it without starting another")
            elif health == "busy":
                self.once("foreign", "warn", f"Port {self.port} is in use but not answering. Not starting another desk")
            elif self.mode == "":
                self.start()
            else:
                key = "restart"
                if self.take_try(key, "desk restarts"):
                    self.say("warn", f"Restarting the desk (try {self.tries[key]['n']} of {MAX_TRIES})")
                    self.start()
                else:
                    self.mode = "gave_up"
            return
        if health != "up":
            if self.mode == "starting" and now - self.started < START_GRACE:
                return
            self.misses += 1
            if self.misses >= HANG_CHECKS:
                self.say("fail", f"Desk did not answer {HANG_CHECKS} checks in a row")
                self.stop_child()
                self.mode = "crashed"
                if self.take_try("restart", "desk restarts"):
                    self.start()
                else:
                    self.mode = "gave_up"
            return
        self.misses = 0
        self.healthy_since = self.healthy_since or now
        self.once("owned", "ok", "Desk is healthy")
        if now - self.healthy_since > HEALTHY_RESET and "restart" in self.tries:
            del self.tries["restart"]
            write_json(self.tries_path, self.tries)
        memory = memory_percent()
        if memory is not None and memory > RAM_LIMIT and now - self.last_ram_restart > RAM_COOLDOWN:
            self.last_ram_restart = now
            self.say("warn", f"RAM at {memory:.0f}% (limit {RAM_LIMIT:.0f}%). Restarting the desk")
            self.stop_child()
            self.start()

    # ---- errors and tests ----------------------------------------------
    def check_errors(self) -> None:
        try:
            size = self.errors.stat().st_size
            if size < self.offset:
                self.offset = 0
            if size == self.offset:
                return
            with self.errors.open("rb") as handle:
                handle.seek(max(self.offset, size - 200_000))
                data = handle.read()
        except OSError:
            return
        cut = data.rfind(b"\n") + 1
        if not cut:
            return
        self.offset = size - (len(data) - cut)
        for block in split_tracebacks(data[:cut].decode("utf-8", errors="replace")):
            label = block.strip().splitlines()[-1][:160]
            if self.take_try("err:" + error_key(block), label):
                self.say("warn", f"Error seen, sending to healer: {label}")
                self.submit("heal", block)

    def check_smoke(self) -> None:
        if self.clock() - self.last_smoke >= SMOKE_EVERY:
            self.last_smoke = self.clock()
            self.submit("smoke", "")

    def submit(self, kind: str, text: str) -> None:
        with self.qlock:
            self.queue.append((kind, text))
            if self.worker is None:
                self.worker = threading.Thread(target=self._work, daemon=True, name="watchdog-heal")
                self.worker.start()

    def _work(self) -> None:
        while True:
            with self.qlock:
                if not self.queue:
                    self.worker = None
                    return
                kind, text = self.queue.pop(0)
            try:
                self.do_work(kind, text)
            except Exception as exc:
                self.say("fail", f"Healer task failed: {exc}")

    def do_work(self, kind: str, text: str) -> None:
        if kind == "smoke":
            from paper_trader.heal_core import run_tests

            result = run_tests(self.root)
            self.say(result["status"], f"Hourly {result['name']}: {result['detail']}")
            if result["status"] == "fail" and self.take_try("smoke", "hourly smoke checks"):
                self.do_work("heal", "Hourly smoke check failed: " + result["detail"])
            return
        result = self.healer.fix(text, "watchdog")
        for row in result["steps"]:
            if row["status"] == "fail":
                self.say("fail", f"{row['name']}: {row['detail']}")
        if result.get("proposal"):
            self.say("warn", f"AI patch for {result['proposal']['target']} awaits approval at /ext_heal.html")

    # ---- loop ----------------------------------------------------------
    def beat(self, running: bool = True) -> None:
        details = {
            "owned": f"Watching the desk on port {self.port}",
            "starting": "Starting the desk",
            "external": f"Watching a desk it did not start on port {self.port}",
            "foreign": f"Port {self.port} is busy",
            "crashed": "Desk crashed",
            "gave_up": "Stopped restarting after 3 tries",
        }
        write_json(self.folder / "watchdog.json", {
            "running": running, "at": time.time(), "pid": os.getpid(), "port": self.port,
            "mode": self.mode, "detail": details.get(self.mode, "Watchdog running"),
            "awake": self.awake, "memory": memory_percent(),
        })

    def tick(self) -> None:
        for check in (self.check_process, self.check_errors, self.check_smoke):
            try:
                check()
            except Exception as exc:
                self.say("fail", f"Watchdog {check.__name__} failed: {exc}")
        try:
            self.beat()
        except OSError:
            pass

    def run(self) -> None:
        stop = self.folder / "watchdog.stop"
        stop.unlink(missing_ok=True)
        self.tries.pop("restart", None)
        with stay_awake() as awake:
            self.awake = awake
            self.say("ok", f"Watchdog started. Anti-sleep: {awake}")
            try:
                while not stop.exists():
                    self.tick()
                    deadline = time.monotonic() + INTERVAL
                    while time.monotonic() < deadline and not stop.exists():
                        time.sleep(1)
            except KeyboardInterrupt:
                pass
            finally:
                self.stop_child()
                stop.unlink(missing_ok=True)
                self.say("warn", "Watchdog stopped")
                self.beat(False)


def single_instance(root: Path):
    folder = control_dir(root)
    folder.mkdir(parents=True, exist_ok=True)
    handle = (folder / "watchdog.lock").open("a+")
    try:
        if os.name == "nt":
            import msvcrt

            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        handle.close()
        return None
    return handle


def run_desk(token: str, port: int) -> int:
    """Serve the desk in this process and shut it down cleanly when the watchdog asks."""
    import traceback

    flag = control_dir(ROOT) / f"desk_stop_{re.sub(r'[^0-9a-f]', '', token)}"
    try:
        from paper_trader import cli, server

        original = server.create_server

        def watch(instance) -> None:
            while not flag.exists():
                time.sleep(0.5)
            instance.shutdown()

        def create(*args, **kwargs):
            instance = original(*args, **kwargs)
            threading.Thread(target=watch, args=(instance,), daemon=True, name="watchdog-stop").start()
            return instance

        server.create_server = create
        return cli.main(["serve", "--here", "--no-browser", "--port", str(port)])
    except KeyboardInterrupt:
        return 0
    except Exception:
        log = ROOT / "logs" / "bot_errors.log"
        log.parent.mkdir(parents=True, exist_ok=True)
        with log.open("a", encoding="utf-8") as handle:
            handle.write(traceback.format_exc() + "\n")
        raise
    finally:
        flag.unlink(missing_ok=True)


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    parser = argparse.ArgumentParser(prog="watchdog_service.py", description="Keep Paper Trader running")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--stop", action="store_true", help="Stop the running watchdog and the desk it started")
    parser.add_argument("--status", action="store_true")
    parser.add_argument("--run-desk", help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    if not 1024 <= args.port <= 65535:
        parser.error("port must be from 1024 to 65535")
    if args.run_desk:
        return run_desk(args.run_desk, args.port)
    if args.stop:
        request_stop(ROOT)
        print("Asked the watchdog to stop.")
        return 0
    if args.status:
        print(json.dumps(watchdog_status(ROOT), indent=2))
        return 0
    from paper_trader.guard import assert_safe_launch

    assert_safe_launch([ROOT])
    lock = single_instance(ROOT)
    if lock is None:
        print("The watchdog is already running.")
        return 0
    with lock:
        Watchdog(ROOT, args.port).run()
    return 0

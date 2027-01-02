"""Self-healing for the desk.

Two paths:
- Deterministic repairs (caches, disposable state files) run on their own.
- LLM patches are proposals only. They are limited to an allowlist of display files
  and are applied only after the user reviews the diff and approves it.
"""

from __future__ import annotations

import argparse
import difflib
import gc
import hashlib
import importlib
import importlib.util
import json
import os
import re
import secrets
import shutil
import sys
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse

from paper_trader import smoke_checks
from paper_trader.heal_common import (
    ROOT, memory_percent, read_json, redact, run_quiet, signal, step, write_atomic, write_json,
)

# Display and study files only. Order, risk, broker, sizing, guard, install, app.js,
# server.py and the healer itself are deliberately absent.
PATCH_ALLOWLIST = {
    "web/app.css": ("layout", "style", "hidden", "overlap", "cut off", "color", "font", "css", "scroll", "visible", "look"),
    "web/study.js": ("study", "studies", "thinkscript", "formula", "indicator"),
    "web/range_print_engine.js": ("range print engine", "range math", "regime", "coil"),
    "web/range_print_ui.js": ("range print", "rangeprint"),
}
RELATED_TESTS = {
    "web/study.js": "web/study.test.mjs",
    "web/range_print_engine.js": "tests/range_print_engine.test.js",
}
# Only state the desk rebuilds by itself. Books, risk, breaker, orders and keys are never reset.
RESETTABLE = ("scan_state.json", "learn_watch.json")
PROTECTED = (
    "paper_state.json", "paper_book.json", "options_book.json", "learn_state.json", "breaker.json",
    "risk_kill.json", "risk_week.json", "risk_prefs.json", "quants_loss.json", "order_ids.json",
    "brackets.json", "live_orders.json",
)
DEFAULT_URL = "https://api.openai.com/v1/chat/completions"
DEFAULT_MODEL = "gpt-4o-mini"
MAX_CHANGED_LINES = 120
SLOW_MS = 500
_LOCK = threading.Lock()

_JS_FORBIDDEN = re.compile(
    r"\b(fetch|XMLHttpRequest|WebSocket|EventSource|sendBeacon|eval|Function|import|require|constructor|"
    r"prototype|__proto__|window|globalThis|self|top|parent|opener|frames|location|cookie|"
    r"localStorage|sessionStorage|indexedDB|innerHTML|outerHTML|insertAdjacentHTML|srcdoc|src|href|"
    r"click|submit|dispatchEvent|postMessage|Worker|post|paperCall|saveLoss|trade|order|orders|live|"
    r"schwab|broker|risk|breaker|confirm|confirmed|auto|heal|approve|createElement|setAttribute|"
    r"Reflect|Proxy|defineProperty|assign|write|writeln|open|atob|fromCharCode|fromCodePoint|"
    r"Image|Audio|form|action|ownerDocument|defaultView|body|documentElement|querySelector|"
    r"querySelectorAll|getElementsBy\w+|closest|parentNode|parentElement|on(?:click|load|error)\w*|"
    r"arguments|caller|callee|importScripts|global)\b"
    r"|/api|https?:|javascript:|<script|\\u|\\x|\\[0-7]|\[\s*[\"'`]",
    re.I,
)
_JS_SAFE_NEW = set(
    "if else for while do return break continue const let var function new typeof instanceof in of "
    "true false null undefined try catch finally throw switch case default async await void "
    "Math Number String Boolean Array Object JSON isFinite isNaN parseFloat parseInt Infinity NaN "
    "Map Set Error Promise Date abs min max floor ceil round trunc sign pow sqrt log exp "
    "length push pop shift unshift slice splice map filter reduce forEach find findIndex some every "
    "includes indexOf join split concat sort reverse fill flat keys values entries has get set add "
    "delete size clear toFixed toString trim toLowerCase toUpperCase startsWith endsWith padStart "
    "isArray from isInteger textContent hidden classList toggle remove contains".split()
)
_IDENT = re.compile(r"[A-Za-z_$][\w$]*")
_STRING = re.compile(r"\"(?:\\.|[^\"\\\n])*\"|'(?:\\.|[^'\\\n])*'")


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def llm_config() -> dict | None:
    key = os.environ.get("HEALER_API_KEY", "").strip()
    if not key:
        return None
    url = os.environ.get("HEALER_API_URL", "").strip() or DEFAULT_URL
    parsed = urlparse(url)
    local = parsed.hostname in {"127.0.0.1", "localhost", "::1"}
    if parsed.scheme != "https" and not (parsed.scheme == "http" and local):
        raise ValueError("HEALER_API_URL must use https (http is allowed only for this computer)")
    if not url.rstrip("/").endswith("/chat/completions"):
        url = url.rstrip("/") + "/chat/completions"
    return {"key": key, "url": url, "model": os.environ.get("HEALER_MODEL", "").strip() or DEFAULT_MODEL}


def llm_status() -> dict:
    try:
        config = llm_config()
    except ValueError as exc:
        return {"configured": False, "detail": str(exc)}
    if not config:
        return {"configured": False, "detail": "No AI model configured. Built-in diagnostics and safe repairs are active."}
    return {"configured": True, "detail": f"AI model {config['model']} can propose patches. Each patch needs your approval."}


def classify(text: str) -> list[str]:
    low = text.lower()
    topics = {
        "tools": r"tool|dock|tab|button",
        "chart": r"chart|layer|candle|graph|timeframe|overlay",
        "speed": r"slow|sluggish|lag|freez|frozen|hang|stuck|memory|ram|stale",
    }
    return [name for name, pattern in topics.items() if re.search(pattern, low)] or ["general"]


def pick_target(text: str) -> str | None:
    low = text.lower().replace("\\", "/")
    for target in PATCH_ALLOWLIST:
        if target.split("/")[-1] in low:
            return target
    # A traceback that names only other files is about code the AI may not touch.
    if "traceback" in low and re.search(r'file "', low):
        return None
    for target, words in PATCH_ALLOWLIST.items():
        if any(word in low for word in words):
            return target
    return None


def _changed(old: str, new: str) -> tuple[list[str], list[str]]:
    added, removed = [], []
    for line in difflib.unified_diff(old.splitlines(), new.splitlines(), lineterm="", n=0):
        if line.startswith("+") and not line.startswith("+++"):
            added.append(line[1:])
        elif line.startswith("-") and not line.startswith("---"):
            removed.append(line[1:])
    return added, removed


def validate_patch(target: str, old: str, new: str) -> None:
    if target not in PATCH_ALLOWLIST:
        raise ValueError(f"{target} is protected. AI patches may not change it")
    if not new.strip() or new == old:
        raise ValueError("The proposed patch changes nothing")
    added, removed = _changed(old, new)
    if len(added) + len(removed) > MAX_CHANGED_LINES:
        raise ValueError(f"The proposed patch is too large (limit {MAX_CHANGED_LINES} changed lines)")
    text = "\n".join(added)
    if target.endswith(".css"):
        if re.search(r"url\s*\(|@import|expression|javascript:|behavior|\\|<|heal", text, re.I):
            raise ValueError("The proposed style patch uses a blocked CSS feature")
        if new.count("{") != new.count("}"):
            raise ValueError("The proposed style patch has unbalanced braces")
        return
    hit = _JS_FORBIDDEN.search(text)
    if hit:
        raise ValueError(f"The proposed patch uses a blocked feature: {hit.group(0)}")
    # The page's globals (and so its order calls) stay out of reach: added code may use
    # only names already in this file, common built-ins, and names it declares itself.
    code = _STRING.sub('""', re.sub(r"(?m)^\s*//.*$", "", text))
    code = re.sub(r"\s//\s.*$", "", code, flags=re.M)
    known = set(_IDENT.findall(old)) | _JS_SAFE_NEW
    known |= set(re.findall(r"\b(?:const|let|var|function)\s+([A-Za-z_$][\w$]*)", code))
    known |= set(re.findall(r"([A-Za-z_$][\w$]*)\s*=>", code))
    for params in re.findall(r"(?:function\s*[\w$]*\s*\(|catch\s*\()([^)]*)\)|\(([^()]*)\)\s*=>", code):
        known |= set(_IDENT.findall(" ".join(params)))
    unknown = sorted(set(_IDENT.findall(re.sub(r"\b\d[\w.]*", "0", code))) - known)
    if unknown:
        raise ValueError("The proposed patch reaches outside its file: " + ", ".join(unknown[:6]))
    if re.search(r"\b(root|desk|bridge|this)\b", code):
        raise ValueError("The proposed patch changes how this file talks to the rest of the desk")
    if re.search(r"\broot\b|\bdesk\b|\bbridge\b", "\n".join(removed)):
        raise ValueError("The proposed patch changes how this file talks to the rest of the desk")


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None  # never forward the key to another address


def ask_llm(config: dict, prompt: str, target: str, source: str) -> dict:
    system = (
        "You repair one file of a local paper-trading desk. Reply with JSON only: "
        '{"summary": "one sentence", "edits": [{"find": "exact unique text", "replace": "new text"}]}. '
        "Keep edits minimal. Do not add network, storage, DOM creation, eval, or calls into other modules. "
        'If this file cannot fix the problem, reply {"summary": "why", "edits": []}.'
    )
    payload = {
        "model": config["model"],
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": f"Problem:\n{redact(prompt)}\n\nFile: {target}\n\n{source}"},
        ],
    }
    request = urllib.request.Request(
        config["url"], data=json.dumps(payload).encode("utf-8"), method="POST",
        headers={"Content-Type": "application/json", "Authorization": "Bearer " + config["key"]},
    )
    try:
        with urllib.request.build_opener(_NoRedirect).open(request, timeout=90) as response:
            raw = response.read(2_000_000)
    except urllib.error.HTTPError as exc:
        raise ValueError(f"The AI service answered HTTP {exc.code}") from None
    except Exception as exc:
        raise ValueError(f"The AI service could not be reached ({exc.__class__.__name__})") from None
    try:
        content = json.loads(raw)["choices"][0]["message"]["content"]
        answer = json.loads(content[content.index("{"): content.rindex("}") + 1])
        if not isinstance(answer.get("edits"), list):
            raise ValueError
        return answer
    except Exception:
        raise ValueError("The AI service sent an unreadable answer") from None


def _clear_caches() -> int:
    cleared = 0
    for module_name, names in (("quotes", ("_CACHE", "_SESSION_CHART")), ("desk_pool", ("_CACHE",))):
        try:
            module = importlib.import_module(f"paper_trader.{module_name}")
            with module._LOCK:
                for name in names:
                    cache = getattr(module, name)
                    cleared += len(cache)
                    cache.clear()
        except Exception:
            continue
    gc.collect()
    return cleared


def _corrupt(path: Path) -> bool:
    if not path.is_file():
        return False
    try:
        return not isinstance(json.loads(path.read_text(encoding="utf-8")), dict)
    except ValueError:
        return True
    except OSError:
        return False


class Healer:
    def __init__(self, root: Path = ROOT, state_dir: Path | None = None, desk=None):
        self.root = Path(root)
        self.state_dir = Path(state_dir) if state_dir else self.root
        self.store = self.state_dir / "desk_state" / "heal_proposals.json"
        self.desk = desk

    # ---- backups -------------------------------------------------------
    def backup(self, path: Path) -> Path:
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
        try:
            name = path.relative_to(self.root).as_posix().replace("/", "__")
        except ValueError:
            name = path.name
        folder = self.root / "backups"
        folder.mkdir(parents=True, exist_ok=True)
        saved = folder / f"{name}.{stamp}.bak"
        data = path.read_bytes()
        saved.write_bytes(data)
        if saved.read_bytes() != data:
            raise OSError("Backup could not be verified")
        return saved

    # ---- deterministic path -------------------------------------------
    def diagnose(self, text: str = "") -> list[dict]:
        steps = []
        topics = classify(text)
        steps.append(step("ok", "Read the report", "Areas: " + ", ".join(topics)))
        started = time.perf_counter()
        steps += smoke_checks.run_all(self.root)
        took = (time.perf_counter() - started) * 1000
        steps.append(step("ok" if took < 5000 else "warn", "Check timing", f"Built-in checks took {took:.0f} ms"))
        lock = getattr(self.desk, "lock", None)
        if lock is not None:
            started = time.perf_counter()
            got = lock.acquire(timeout=3)
            waited = (time.perf_counter() - started) * 1000
            if got:
                lock.release()
            steps.append(step("ok" if got and waited < SLOW_MS else "warn", "Desk responsiveness",
                              f"Desk lock answered in {waited:.0f} ms" if got else "Desk lock was busy for over 3 s"))
        memory = memory_percent()
        if memory is not None:
            steps.append(step("ok" if memory <= 80 else "warn", "Memory", f"{memory:.0f}% of system RAM in use"))
        free = shutil.disk_usage(self.root).free / 1e9
        steps.append(step("ok" if free >= 0.5 else "warn", "Disk space", f"{free:.1f} GB free"))
        ext = sys.modules.get("paper_trader.ext")
        for name, error in dict(getattr(ext, "ERRORS", {})).items():
            steps.append(step("fail", "Add-on failed to load", f"{name}: {error}"))
        server = sys.modules.get("paper_trader.server")
        if self.desk is not None and server is not None:
            stale = [name for name, body in server._STATIC_BYTES.items()
                     if (self.root / "web" / name).is_file() and (self.root / "web" / name).read_bytes() != body]
            steps.append(step("warn", "Served page files", "Restart the desk to load: " + ", ".join(stale[:6]))
                         if stale else step("ok", "Served page files", "The desk serves the files on disk"))
        return steps

    def repair(self) -> list[dict]:
        steps = [step("ok", "Cleared caches", f"{_clear_caches()} cached market and feed entries dropped")]
        reset = []
        for name in RESETTABLE:
            path = self.state_dir / name
            if _corrupt(path):
                try:
                    saved = self.backup(path)
                    path.unlink()
                    reset.append(name)
                    steps.append(step("ok", f"Reset {name}", f"Unreadable file saved as backups/{saved.name}"))
                except OSError as exc:
                    steps.append(step("fail", f"Reset {name}", str(exc)))
        held = [name for name in PROTECTED if _corrupt(self.state_dir / name)]
        for name in held:
            steps.append(step("fail", f"Check {name}", "Unreadable. Left untouched because it holds trading or risk data"))
        if not reset and not held:
            steps.append(step("ok", "State files", "All state files are readable"))
        return steps

    def fix(self, text: str, source: str = "user", target: str | None = None, client: list | None = None) -> dict:
        text = str(text or "").strip()[:8000]
        if not text:
            raise ValueError("Describe the problem first")
        if target and target not in PATCH_ALLOWLIST:
            raise ValueError(f"{target} is protected. AI patches may not change it")
        with _LOCK:
            steps = self.diagnose(text) + self.repair()
            for row in (client or [])[:40]:
                if isinstance(row, dict) and row.get("status") in {"ok", "warn", "fail"}:
                    steps.append(step(row["status"], str(row.get("name", "Page"))[:80], str(row.get("detail", ""))[:400]))
        proposal = None
        try:
            config = llm_config()
            if not config:
                steps.append(step("warn", "AI patch", llm_status()["detail"]))
            else:
                chosen = target or pick_target(text)
                if not chosen:
                    steps.append(step("warn", "AI patch", "No patchable file matches. Order, risk, broker and core desk code is protected"))
                else:
                    proposal = self.propose(config, text, chosen, source)
                    steps.append(step("warn", "AI patch proposed", f"{chosen}: waiting for your approval. Nothing was changed"))
        except (ValueError, OSError) as exc:
            steps.append(step("warn", "AI patch", str(exc)))
        failed = sum(row["status"] == "fail" for row in steps)
        signal(self.root, "fail" if failed else "ok",
               f"Healer ({source}): {len(steps)} steps, {failed} failed" + (f", patch proposed for {proposal['target']}" if proposal else ""))
        return {"ok": not failed, "steps": steps, "proposal": proposal}

    # ---- LLM proposals -------------------------------------------------
    def proposals(self) -> list[dict]:
        rows = read_json(self.store, [])
        return [row for row in rows if isinstance(row, dict)] if isinstance(rows, list) else []

    def public_proposals(self) -> list[dict]:
        return [{k: v for k, v in row.items() if k != "content"} for row in self.proposals() if row.get("state") == "pending"]

    def _save(self, row: dict) -> None:
        rows = [item for item in self.proposals() if item.get("id") != row["id"]]
        if row["state"] != "pending":
            row = {k: v for k, v in row.items() if k != "content"}
        write_json(self.store, (rows + [row])[-10:])

    def _target(self, target: str) -> Path:
        if target not in PATCH_ALLOWLIST:
            raise ValueError(f"{target} is protected. AI patches may not change it")
        path = self.root / target
        if path.is_symlink() or path.resolve() != self.root.resolve() / target:
            raise ValueError("That file is a link and cannot be patched")
        return path

    def propose(self, config: dict, text: str, target: str, source: str) -> dict:
        original = self._target(target).read_bytes()
        crlf = b"\r\n" in original
        old = original.decode("utf-8").replace("\r\n", "\n")
        answer = ask_llm(config, text, target, old)
        summary = redact(str(answer.get("summary") or "Proposed fix"))[:300]
        if not answer["edits"]:
            raise ValueError("The AI model found no fix in " + target + ": " + summary)
        new = old
        for edit in answer["edits"][:20]:
            find = edit.get("find") if isinstance(edit, dict) else None
            replace = edit.get("replace") if isinstance(edit, dict) else None
            if not isinstance(find, str) or not isinstance(replace, str) or not find or new.count(find) != 1:
                raise ValueError("The AI model sent an edit that does not match the file")
            new = new.replace(find, replace.replace("\r\n", "\n"))
        validate_patch(target, old, new)
        diff = "\n".join(difflib.unified_diff(old.splitlines(), new.splitlines(), "a/" + target, "b/" + target, lineterm=""))
        content = new.replace("\n", "\r\n") if crlf else new
        row = {"id": secrets.token_hex(6), "target": target, "summary": summary, "diff": diff,
               "base": _sha(original), "digest": _sha(content.encode("utf-8")), "source": source,
               "at": int(time.time()), "state": "pending", "content": content}
        with _LOCK:
            self._save(row)
        return {k: v for k, v in row.items() if k != "content"}

    def _pending(self, proposal_id: str) -> dict:
        for row in self.proposals():
            if row.get("id") == proposal_id and row.get("state") == "pending":
                return row
        raise ValueError("That proposal is no longer pending")

    def reject(self, proposal_id: str) -> dict:
        with _LOCK:
            row = self._pending(proposal_id)
            row["state"] = "rejected"
            self._save(row)
        signal(self.root, "warn", f"Patch for {row['target']} rejected")
        return {"ok": True, "steps": [step("ok", "Proposal rejected", "No file was changed")]}

    def approve(self, proposal_id: str, digest: str, approved: bool) -> dict:
        if approved is not True:
            raise ValueError("Approve the patch explicitly before it is applied")
        with _LOCK:
            row = self._pending(proposal_id)
            path = self._target(row["target"])
            original = path.read_bytes()
            content = str(row.get("content", "")).encode("utf-8")
            if digest != row.get("digest") or _sha(content) != digest:
                raise ValueError("The patch differs from the one you reviewed")
            if _sha(original) != row.get("base"):
                row["state"] = "stale"
                self._save(row)
                raise ValueError("The file changed after this proposal was made. Run Fix & Verify again")
            validate_patch(row["target"], original.decode("utf-8").replace("\r\n", "\n"),
                           content.decode("utf-8").replace("\r\n", "\n"))
            saved = self.backup(path)
            steps = [step("ok", "Backup", f"backups/{saved.name}")]
            try:
                write_atomic(path, content)
                steps.append(step("ok", "Patch applied", row["target"]))
                for check in self.verify(row["target"]):
                    steps.append(check)
                failed = any(item["status"] == "fail" for item in steps)
            except Exception as exc:
                steps.append(step("fail", "Verification", str(exc)))
                failed = True
            if failed:
                write_atomic(path, saved.read_bytes())
                restored = path.read_bytes() == original
                steps.append(step("fail", "Rolled back", f"{row['target']} restored from backup" if restored
                                  else f"Restore failed. Copy backups/{saved.name} back by hand"))
            row["state"] = "rolled_back" if failed else "applied"
            self._save(row)
            if not failed:
                steps.append(step("warn", "Restart needed", "Restart the desk to load the patched file"))
        signal(self.root, "fail" if failed else "ok",
               f"Patch for {row['target']} " + ("failed verification and was rolled back" if failed else "applied and verified"))
        return {"ok": not failed, "steps": steps}

    # ---- verification --------------------------------------------------
    def verify(self, target: str):
        problems = smoke_checks.compile_problems(self.root)
        yield step("fail", "py_compile", "; ".join(problems[:3])) if problems else step("ok", "py_compile", "Python files compile")
        if problems:
            return
        node = shutil.which("node")
        if target.endswith(".js"):
            if node:
                code, out = run_quiet([node, "--check", target], self.root, 30)
                yield step("fail" if code else "ok", "JavaScript syntax", out[-300:] if code else "Syntax is valid")
                if code:
                    return
            else:
                yield step("warn", "JavaScript syntax", "Skipped: Node.js is not installed")
        result = run_tests(self.root)
        yield result
        if result["status"] == "fail":
            return
        related = RELATED_TESTS.get(target)
        if node and related and (self.root / related).is_file():
            code, out = run_quiet([node, related], self.root, 60)
            yield step("fail" if code else "ok", related, out[-300:] if code else "Passed")
            if code:
                return
        yield run_ui_check(self.root)


def run_tests(root: Path = ROOT) -> dict:
    """pytest on the smoke suite when available, else the same checks from the shipped module."""
    smoke = root / "tests" / "test_smoke.py"
    if smoke.is_file() and importlib.util.find_spec("pytest"):
        code, out = run_quiet([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "tests/test_smoke.py"], root, 180)
        name = "pytest"
    else:
        code, out = run_quiet([sys.executable, str(root / "healer.py"), "--smoke"], root, 180)
        name = "Smoke checks"
    tail = " | ".join(line for line in out.strip().splitlines()[-4:])[-400:]
    return step("fail" if code else "ok", name, tail or ("Failed" if code else "Passed"))


def run_ui_check(root: Path = ROOT) -> dict:
    try:
        present = importlib.util.find_spec("playwright.sync_api") is not None
    except (ImportError, ValueError):
        present = False
    if not present:
        return step("warn", "Headless UI check", "Skipped: Playwright is not installed")
    code, out = run_quiet([sys.executable, str(root / "healer.py"), "--ui-check"], root, 120)
    tail = (out.strip().splitlines() or ["No output"])[-1][-400:]
    return step({0: "ok", 3: "warn"}.get(code, "fail"), "Headless UI check", tail)


def ui_check() -> int:
    """Open a throwaway desk in a headless browser. All POST requests are blocked."""
    import tempfile

    from playwright.sync_api import sync_playwright

    from paper_trader.server import create_server

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        server = create_server(Path(folder) / "paper_state.json", 0)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{server.server_address[1]}"
        try:
            with sync_playwright() as play:
                browser = None
                for options in ({}, {"channel": "msedge"}, {"channel": "chrome"}):
                    try:
                        browser = play.chromium.launch(headless=True, **options)
                        break
                    except Exception:
                        continue
                if browser is None:
                    print("Skipped: no headless browser is installed")
                    return 3
                page = browser.new_page(viewport={"width": 1280, "height": 800})
                errors: list[str] = []
                page.on("pageerror", lambda err: errors.append(str(err)))
                page.route("**/*", lambda route: route.continue_()
                           if route.request.method == "GET" and route.request.url.startswith(base + "/") else route.abort())
                page.goto(base + "/index.html", wait_until="load", timeout=30000)
                page.locator('#open-tools:visible, .tabbar [data-tab="study"]:visible, [data-desk-page="study"]:visible').first.click(timeout=15000)
                page.wait_for_selector('[data-dock-page="home"]', state="visible", timeout=10000)
                page.goto(base + "/ext_heal.html", wait_until="load", timeout=15000)
                page.wait_for_selector("#heal-fix", timeout=10000)
                browser.close()
                if errors:
                    print("Page error: " + errors[0])
                    return 1
        finally:
            server.shutdown()
            server.server_close()
    print("Desk, Tools and the diagnostics page loaded without script errors")
    return 0


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    parser = argparse.ArgumentParser(prog="healer.py", description="Paper Trader diagnostics and safe repairs")
    parser.add_argument("problem", nargs="*", help="What is wrong")
    parser.add_argument("--target", choices=sorted(PATCH_ALLOWLIST), help="File for an AI proposal")
    parser.add_argument("--smoke", action="store_true", help="Run smoke checks only")
    parser.add_argument("--ui-check", action="store_true", help="Run the headless UI check only")
    args = parser.parse_args(argv)
    if args.ui_check:
        try:
            return ui_check()
        except Exception as exc:
            print("UI check failed: " + " ".join(str(exc).split())[:300])
            return 1
    if args.smoke:
        steps = smoke_checks.run_all(ROOT)
    else:
        result = Healer().fix(" ".join(args.problem) or "general check", "cli", args.target)
        steps = result["steps"]
        if result["proposal"]:
            print(result["proposal"]["diff"])
            print("Approve or reject this patch at http://127.0.0.1:8765/ext_heal.html")
    for row in steps:
        print(f"{row['icon']} {row['name']}: {row['detail']}")
    return 1 if any(row["status"] == "fail" for row in steps) else 0

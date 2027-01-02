"""Smoke checks that ship with the desk. tests/test_smoke.py and the watchdog both call these.

All numbers here are fixed test inputs. Nothing touches the quote feed, the journal, or a broker.
"""

from __future__ import annotations

import py_compile
import re
import tempfile
from pathlib import Path

from paper_trader.heal_common import ROOT, step

REQUIRED_IDS = (
    "open-tools", "view-study", "tools-index", "tools-ticker-boxes",
    "view-chart", "candles", "layers", "layers-toggle", "frame-bar", "status",
)
REQUIRED_HANDLERS = ("showDock", "hideTools", "backFromToolPage", "showPhoneTab", "drawCandles", "paintLayers")
REQUIRED_FILES = (
    "launch.py", "paper_trader/__init__.py", "paper_trader/server.py", "paper_trader/catalog.txt",
    "web/index.html", "web/app.js", "web/app.css",
)


def _text(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="replace")


def static_problems(root: Path = ROOT) -> list[str]:
    problems = [f"missing {name}" for name in REQUIRED_FILES if not (root / name).is_file()]
    server, index = root / "paper_trader" / "server.py", root / "web" / "index.html"
    wanted: set[str] = set()
    if server.is_file():
        block = re.search(r"^STATIC = \{(.*?)^\}", _text(server), re.S | re.M)
        if block:
            wanted.update(re.findall(r':\s*"([^"]+)"', block.group(1)))
    if index.is_file():
        for ref in re.findall(r'<(?:script|link)\b[^>]*?(?:src|href)="([^"#?]+)', _text(index)):
            if "://" not in ref and not ref.lstrip("/").startswith(("ext_bundle.", "api/")):
                wanted.add(ref.lstrip("/"))
    for name in sorted(wanted):
        path = root / "web" / name
        if not path.is_file():
            if f"missing web/{name}" not in problems:
                problems.append(f"missing web/{name}")
        elif path.stat().st_size == 0:
            problems.append(f"empty web/{name}")
    return problems


def dom_problems(root: Path = ROOT) -> list[str]:
    index, app = root / "web" / "index.html", root / "web" / "app.js"
    if not index.is_file() or not app.is_file():
        return ["web/index.html or web/app.js is missing"]
    html, script = _text(index), _text(app)
    ids = set(re.findall(r'\bid="([^"]+)"', html))
    problems = [f"missing #{name}" for name in REQUIRED_IDS if name not in ids]
    problems += [f"missing handler {name}()" for name in REQUIRED_HANDLERS
                 if not re.search(rf"\bfunction {name}\s*\(", script)]
    if "open-tools" not in script:
        problems.append("Tools button is not wired in app.js")
    pages = set(re.findall(r'data-dock-page="([^"]+)"', html))
    tabs = set(re.findall(r'data-dock="([^"]+)"', html))
    links = set(re.findall(r'data-open-dock="([^"]+)"', html))
    problems += [f"Tools link '{name}' has no page" for name in sorted((tabs | links) - pages)]
    problems += [f"Tools link '{name}' has no tab" for name in sorted(links - tabs)]
    return problems


def compile_problems(root: Path = ROOT) -> list[str]:
    problems = []
    files = sorted(root.glob("*.py")) + sorted((root / "paper_trader").rglob("*.py"))
    with tempfile.TemporaryDirectory() as folder:
        for path in files:
            try:
                py_compile.compile(str(path), cfile=str(Path(folder) / "out.pyc"), doraise=True)
            except (py_compile.PyCompileError, OSError, ValueError) as exc:
                problems.append(f"{path.relative_to(root).as_posix()}: {str(exc).strip()[-300:]}")
    return problems


def _expect(problems: list[str], good: str) -> str:
    if problems:
        raise AssertionError("; ".join(problems[:8]))
    return good


def check_static(root: Path = ROOT) -> str:
    return _expect(static_problems(root), "All desk files are present")


def check_dom(root: Path = ROOT) -> str:
    return _expect(dom_problems(root), "Tools and Chart elements and handlers are present")


def check_compile(root: Path = ROOT) -> str:
    return _expect(compile_problems(root), "All Python files compile")


def check_math(root: Path = ROOT) -> str:
    from paper_trader.backtest import max_drawdown
    from paper_trader.indicators import rsi, sma
    from paper_trader.zones import zone

    assert sma([1.0, 2.0, 3.0, 4.0], 2) == [None, 1.5, 2.5, 3.5], "sma is wrong"
    assert abs(max_drawdown([100.0, 80.0, 120.0]) - 0.2) < 1e-9, "max drawdown is wrong"
    last = rsi([float(v) for v in range(1, 40)], 14)[-1]
    assert last is not None and 99 <= last <= 100, "rsi is wrong"
    assert zone("America/New_York") is not None
    return "Indicator math and time zones work"


def check_safety(root: Path = ROOT) -> str:
    from paper_trader.guard import foreign_scripts_status
    from paper_trader.server import CONFIRM_PATHS, assert_pack_seal, mode_guard, order_rules_probe

    mode_guard("paper")
    try:
        mode_guard("unknown")
    except ValueError:
        pass
    else:
        raise AssertionError("mode guard accepted an unknown mode")
    assert {"/api/paper/trade", "/api/paper/ticket", "/api/paper/halt"} <= CONFIRM_PATHS, "confirm rules missing"
    ok, detail = order_rules_probe()
    assert ok, detail
    scripts = foreign_scripts_status(root)
    assert scripts["ok"], scripts["detail"]
    assert_pack_seal(root)
    return "Order rules, confirmations, script guard, and version seal pass"


CHECKS = (
    ("Static files", check_static),
    ("Page elements and handlers", check_dom),
    ("Python compile", check_compile),
    ("Indicator math", check_math),
    ("Safety rules", check_safety),
)


def run_all(root: Path = ROOT) -> list[dict]:
    results = []
    for name, check in CHECKS:
        try:
            results.append(step("ok", name, check(root)))
        except Exception as exc:
            results.append(step("fail", name, str(exc) or exc.__class__.__name__))
    return results

"""Score closed bars and remember which study matched the next close.

The score uses bars that have already printed. It is not a forecast.
The last bar never receives an arrow. Orders stay on the paper account.

The scorer is its own process. Closing the desk window does not stop it.
It keeps going while the computer is on and you are signed in. Starting it
at sign-in is optional and is turned on from the desk, never automatically.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

from paper_trader.indicators import squeeze, squeeze_alert
from paper_trader.model import Bar
from paper_trader.strategy_board import strategy_snapshot
from paper_trader.zones import zone
from paper_trader import quotes

SECTORS = ("SMH", "VGT", "ARKW", "QQQ", "SPMO", "COPX", "ARKQ", "MGK", "CIBR", "UGA", "AIRR", "GRID")
WATCH = ("BTC-USD", "ETH-USD", "XRP-USD", "XLM-USD", "SOL-USD", "SPY") + SECTORS
MIN_SEEN = 8
PRECISE_SEEN = 20
PRECISE_RATE = 0.60
PICK_LIMIT = 5
PICK_AIM = 3
PICK_GAP = 5
SCAN_LIMIT = 10
WATCH_LIMIT = 24
PICK_NOTE = "Scan finished. Green signal on each name. Three to five, and no more. Not a forecast."
EMPTY_NOTE = "No market cleared the bar today."
WALK_NOTE = "Ten names, then three to five. Green signals come on when the scan finishes."
SCAN_PAUSE = 0.12
INTERVAL = 18.0
STALE_SECONDS = 90.0
PASS_BATCH = 2
_DENVER = zone("America/Denver")
_NEW_YORK = zone("America/New_York")
DEFAULT_RULE = "True momentum 5/3 with the candle"
_SYMBOL = re.compile(r"^[A-Za-z0-9.^=-]{1,16}$")
_WATCH_LOCK = threading.Lock()
_ES_CONTINUOUS = 0x80000000
_ES_SYSTEM_REQUIRED = 0x00000001

# Bot-on learning covers every desk section/page, including ones scrolled away.
# register_desk_page() adds new shipped sections automatically into the learner.
_DESK_PAGES: list[tuple[str, str]] = [
    ("markets", "Markets · Daily scan and pins"),
    ("chart", "Chart · closed-bar price read"),
    ("trade", "Trade · paper ticket and Auto"),
    ("study", "Study · process / lesson score"),
    ("strategies", "Strategies · classic board"),
    ("productscan", "Product Scan · top 20 per type · best strategy"),
    ("squeeze", "Squeeze scan · catalog walk"),
    ("scorecard", "Rank Board · indexes, Coil A+, day bias"),
    ("scout", "Scout Sheet · Stance, Flow Split, Coil A+, Average Pins, Night Rule"),
    ("fibs", "Fibs Lab · TOS retracements · extensions · TF scan"),
    ("cycle", "Cycle Desk · stages, Defensive Shield, Risk Rebound"),
    ("forecast", "Forecaster · price levels confidence Swing Guard"),
    ("home", "Tools home · full-screen desk index"),
    ("outlook", "Market Outlook · day week month board"),
    ("internals", "Internals · market gauges"),
    ("frames", "Timeframes · multi-TF Edge"),
    ("readings", "big4indicator · tape proxies"),
    ("deskpool", "Desk Pool · Big Prints · Form Prints · Civic Trades"),
    ("leanbook", "Lean Book · Coil Spark · Stack Climb · Seat High · Cash Guard"),
    ("latchdesk", "Latch Desk · Edge Latch · Coil Latch · Twin Rail · Desk Manage"),
    ("f401k", "Master 401k · IRS limits · k401 scanner · GREEN signals · /api/tools/master-401k"),
    ("optionsdesk", "Options · product-class strikes · scanner · GREEN/RED · /api/tools/option-finder"),
    ("quants", "Quants & Volume Spikes · regime · RVOL · closed bars"),
    ("rangeprint", "Range Print · closed-bar range"),
    ("journal", "Journal · paper fills and timing"),
    ("backtest", "Backtest · closed-bar replay"),
    ("signals", "Signals · desk checks"),
    ("alerts", "Notifications & Alerts · queued desk alerts"),
]


def register_desk_page(page_id: str, label: str = "") -> None:
    """Add a new desk section to bot-on learning after a ship. Idempotent."""
    key = str(page_id or "").strip().lower()
    if not key:
        return
    for existing, _label in _DESK_PAGES:
        if existing == key:
            return
    _DESK_PAGES.append((key, str(label or key)))


def desk_pages() -> list[tuple[str, str]]:
    """All desk sections the bot-on learner covers (auto-grows via register_desk_page)."""
    return list(_DESK_PAGES)


def page_snapshot(
    page_id: str,
    *,
    symbol: str,
    lesson: dict,
    board: dict,
    scan: dict | None = None,
    timing: dict | None = None,
) -> dict:
    """One closed-bar pass for a desk page while the bot is on."""
    page = str(page_id or "")
    label = next((name for key, name in _DESK_PAGES if key == page), page)
    base = {
        "page": page,
        "label": label,
        "symbol": symbol,
        "at": time.time(),
        "as_of": lesson.get("as_of") or "",
        "source": "bot-on",
    }
    if page in {"study", "chart", "trade", "signals"}:
        base.update(
            {
                "rule": lesson.get("rule") or "",
                "setup": lesson.get("setup") or "",
                "mood": lesson.get("mood") or {},
                "seen": lesson.get("seen"),
                "matched": lesson.get("matched"),
            }
        )
    elif page == "strategies":
        base.update({"best": board.get("best") or "", "rows": len(board.get("rows") or []), "board_as_of": board.get("as_of") or ""})
    elif page in {"markets", "squeeze"}:
        raw = scan or {}
        base.update(
            {
                "scanned": int(raw.get("cursor") or raw.get("scanned") or 0),
                "total": int(raw.get("total") or 0),
                "done": bool(raw.get("done")),
            }
        )
    elif page == "readings":
        base.update({"rule": lesson.get("rule") or "", "setup": lesson.get("setup") or "", "name": "big4indicator"})
    elif page == "journal":
        tone = timing or {}
        base.update({"prefer_fire": bool(tone.get("prefer_fire")), "timing_note": str(tone.get("note") or "")})
    elif page == "backtest":
        rows = board.get("rows") or []
        ready = [row for row in rows if row.get("ready")]
        base.update({"strategies_ready": len(ready), "best": board.get("best") or ""})
    elif page == "frames":
        base.update({"note": "Multi-TF Edge uses each timeframe's own closed bars when the page is open; bot-on keeps the daily lesson warm."})
    elif page == "internals":
        base.update(
            {
                "note": "Market gauges plus desk Squeeze · TMO · big4indicator · stack · MTF refresh while the desk is open; bot-on keeps watched markets scored.",
            }
        )
    elif page == "scorecard":
        base.update(
            {
                "note": "Rank Board: index/sector strength, Coil A+, and swing/day/flat day bias from closed bars. Own desk name only.",
            }
        )
    elif page == "scout":
        base.update(
            {
                "note": "Scout Sheet: Desk Stance, Flow Split, Coil A+, Average Pins, Night Rule from closed bars. Own desk names only.",
            }
        )
    elif page == "cycle":
        base.update(
            {
                "note": "Cycle Desk: closed-bar stages, top/bottom marks, Defensive Shield, and Risk Rebound. Own desk names only.",
            }
        )
    elif page == "forecast":
        base.update(
            {
                "note": "Forecaster: concrete support · resistance · invalidate, base · bull · bear with confidence, Swing Guard · Risk Seat. Complements Outlook. Not a crystal ball.",
            }
        )
    elif page == "leanbook":
        base.update(
            {
                "note": "Lean Book: Coil Spark · Stack Climb · Seat High · Book Sync categories plus Cash Guard for a paper small book. Own desk names only.",
            }
        )
    elif page == "productscan":
        base.update(
            {
                "best": board.get("best") or "",
                "rows": len(board.get("rows") or []),
                "note": "Product Scan: top 20 stocks · ETFs · futures · crypto; best installed strategy per type from closed-bar scores. Feeds Strategies paper path; Edge · Best setup · Yes stay.",
            }
        )
    elif page == "outlook":
        base.update(
            {
                "note": "Market Outlook: Day · Week · Month closed-bar board on SPY. Guidance only.",
            }
        )
    elif page == "home":
        base.update(
            {
                "note": "Tools home: full-screen desk index. Bot-on keeps every Tools page warm.",
            }
        )
    elif page == "fibs":
        base.update({"note": "Fibs Lab: closed-bar retracements and extensions. Bot-on keeps the daily lesson warm."})
    elif page == "f401k":
        base.update({"note": "Master 401k: IRS limits and scanner stay on the page. Bot-on keeps the closed-bar lesson warm."})
    elif page == "optionsdesk":
        base.update({"note": "Options: Schwab chain only. Bot-on keeps the underlying closed-bar lesson warm. No contract is invented."})
    elif page == "quants":
        base.update({"note": "Quants & Volume Spikes: regime, RVOL, and volume spikes from closed bars. Bot-on keeps that lesson warm."})
    elif page == "rangeprint":
        base.update({"note": "Range Print: closed-bar range. Bot-on keeps the daily lesson warm."})
    elif page == "alerts":
        base.update({"note": "Notifications & Alerts: queued desk alerts. Bot-on keeps the closed-bar lesson warm. Alerts do not place orders."})
    else:
        # New registered pages still get a warm pass from the closed-bar lesson.
        base.update({"rule": lesson.get("rule") or "", "setup": lesson.get("setup") or "", "auto": True})
    return base


def _kernel():
    if os.name != "nt":
        return None
    try:
        import ctypes

        return ctypes.windll.kernel32
    except (ImportError, AttributeError, OSError):
        return None


def wall_power(kernel=None) -> bool:
    """True on wall power or when Windows does not say. False only on battery."""
    kernel = kernel if kernel is not None else _kernel()
    if kernel is None:
        return False
    import ctypes

    class _Power(ctypes.Structure):
        _fields_ = [
            ("ACLineStatus", ctypes.c_ubyte),
            ("BatteryFlag", ctypes.c_ubyte),
            ("BatteryLifePercent", ctypes.c_ubyte),
            ("SystemStatusFlag", ctypes.c_ubyte),
            ("BatteryLifeTime", ctypes.c_ulong),
            ("BatteryFullLifeTime", ctypes.c_ulong),
        ]

    status = _Power()
    if not kernel.GetSystemPowerStatus(ctypes.byref(status)):
        return True
    return status.ACLineStatus != 0


def hold_awake(on: bool, kernel=None) -> bool:
    """Ask Windows not to sleep while this thread runs. The screen can still turn off."""
    kernel = kernel if kernel is not None else _kernel()
    if kernel is None:
        return False
    flags = _ES_CONTINUOUS | (_ES_SYSTEM_REQUIRED if on else 0)
    return bool(kernel.SetThreadExecutionState(flags))


def awake_state(kernel=None) -> str:
    kernel = kernel if kernel is not None else _kernel()
    if kernel is None:
        return ""
    if wall_power(kernel):
        return "wall" if hold_awake(True, kernel) else ""
    hold_awake(False, kernel)
    return "battery"


def awake_note(state: str) -> str:
    if state == "wall":
        return " · Keeps this computer awake on wall power"
    if state == "battery":
        return " · On battery, Windows can still sleep"
    return ""


def mood(bars: list[Bar], length: int = 20) -> dict:
    """Fear, neutral, or greed from where the last close sits in the recent range."""
    window = max(5, int(length))
    if len(bars) < window:
        return {"score": None, "label": "Waiting", "note": "Not enough closed bars for a fear or greed score."}
    recent = bars[-window:]
    high = max(bar.high for bar in recent)
    low = min(bar.low for bar in recent)
    span = high - low
    last = recent[-1].close
    position = (last - low) / span if span > 0 else 0.5
    earlier = recent[0].close
    change = (last - earlier) / earlier if earlier else 0.0
    thrust = min(1.0, max(0.0, 0.5 + change / 0.3))
    score = int(round(100 * (0.65 * position + 0.35 * thrust)))
    if score <= 35:
        label = "Fear"
    elif score >= 65:
        label = "Greed"
    else:
        label = "Neutral"
    return {
        "score": score,
        "label": label,
        "note": f"{label} {score}. The last close sits in the recent range. Not a forecast.",
    }


def closed_bars(bars: list[Bar], symbol: str, now: datetime | None = None) -> list[Bar]:
    """Bars whose day is over. Today's bar still moves, so it never makes a signal.

    Crypto days end at midnight UTC. Stocks, ETFs, and futures use the New York date,
    and today's bar waits for the next day so an after-hours print cannot change it.
    """
    if not bars:
        return bars
    moment = now or datetime.now(timezone.utc)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    zone = timezone.utc if str(symbol or "").upper().endswith("-USD") else _NEW_YORK
    today = moment.astimezone(zone).date().isoformat()
    return bars[:-1] if bars[-1].date >= today else bars


def buy_setup(bars: list[Bar]) -> str:
    """A daily buy only when five squeeze dots are on and momentum is rising.

    A fade is an exit, so it does not count as a new buy setup.
    """
    if len(bars) < 5:
        return ""
    state = squeeze([bar.high for bar in bars], [bar.low for bar in bars], [bar.close for bar in bars])
    alert = squeeze_alert(state["level"], state["momentum"])
    if alert["kind"] == "dots" and alert["side"] == "buy":
        return "buy"
    return ""


def score_row(bars: list[Bar], symbol: str = "") -> dict:
    """Closed-bar score plus the latest closed bar's setup. Today's moving bar is left out."""
    if symbol:
        bars = closed_bars(bars, symbol)
    lesson = fit(bars)
    return {
        "rule": lesson["rule"],
        "seen": lesson["seen"],
        "matched": lesson["matched"],
        "average": lesson["average"],
        "squeeze": lesson["squeeze"],
        "calc": lesson["calc"],
        "smooth": lesson["smooth"],
        "candle": lesson["candle"],
        "mood": lesson["mood"],
        "as_of": bars[-1].date if bars else "",
        "setup": buy_setup(bars),
    }


def precise_rate(seen: int, matched: int) -> float | None:
    """The past match rate once a reading has enough closed bars. Not a forecast."""
    if seen < PRECISE_SEEN:
        return None
    rate = matched / seen
    if rate < PRECISE_RATE:
        return None
    return rate


def best_picks(qualified: list[dict]) -> list[dict]:
    """Three to five names from the ten. Never more than five.

    The ten are the highest closed-bar scores. Names tied with the best
    score stay. A name within 5 points stays while there is room under five.
    When fewer than three are that close, the next names from the ten fill
    the seats until there are three. Once three seats are filled, a name
    more than 5 points below the best stays off.
    """
    if not qualified:
        return []
    field = qualified[:SCAN_LIMIT]
    best = int(field[0]["rate"])
    kept: list[dict] = []
    seen_names: set[str] = set()
    for item in field:
        symbol = str(item.get("symbol") or "")
        if not symbol or symbol in seen_names:
            continue
        if len(kept) >= PICK_LIMIT:
            break
        rate = int(item["rate"])
        fill = len(kept) < PICK_AIM
        close_enough = best - rate <= PICK_GAP
        if rate == best or fill or close_enough:
            seen_names.add(symbol)
            kept.append(item)
            continue
        break
    return kept


def rank_today(rows: list[dict]) -> list[dict]:
    """The ten highest closed-bar scores, narrowed to three to five."""
    return best_picks(rank_leaders(rows))


def pick_note(picks: list[dict], done: bool = True) -> str:
    if not done:
        return WALK_NOTE
    if picks:
        return PICK_NOTE
    return EMPTY_NOTE


def desk_day(now: datetime | None = None) -> str:
    """The paper desk's calendar day in America/Denver."""
    moment = now or datetime.now(timezone.utc)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(_DENVER).date().isoformat()


def _current_rows(rows: list[dict]) -> list[dict]:
    """Rows from the newest scan day. Older saved rows stay out of the board."""
    if any(str(row.get("scanned_on") or "") for row in rows):
        day = max(str(row.get("scanned_on") or "") for row in rows)
        return [row for row in rows if str(row.get("scanned_on") or "") == day]
    dated = [row for row in rows if str(row.get("as_of") or "")]
    if not dated:
        return []
    day = max(str(row.get("as_of") or "") for row in dated)
    return [row for row in dated if str(row.get("as_of") or "") == day]


def rank_leaders(rows: list[dict]) -> list[dict]:
    """The strongest closed-bar scores from the daily scan. At most ten.

    A reading needs 20 closed bars and a match rate of at least 60 percent.
    The number is the past match rate. It is not a forecast.
    """
    qualified: list[dict] = []
    for row in _current_rows(rows):
        symbol = str(row.get("symbol") or "")
        if not symbol:
            continue
        seen = int(row.get("seen") or 0)
        matched = int(row.get("matched") or 0)
        rate = precise_rate(seen, matched)
        if rate is None:
            continue
        qualified.append({
            "symbol": symbol,
            "rate": int(round(rate * 100)),
            "seen": seen,
            "matched": matched,
            "as_of": str(row.get("as_of") or ""),
            "rule": str(row.get("rule") or ""),
            "setup": "buy" if str(row.get("setup") or "") == "buy" else "",
        })
    qualified.sort(key=lambda item: (-int(item["rate"]), -int(item["seen"]), str(item["symbol"])))
    kept: list[dict] = []
    seen_names: set[str] = set()
    for item in qualified:
        if item["symbol"] in seen_names:
            continue
        seen_names.add(item["symbol"])
        kept.append(item)
        if len(kept) >= SCAN_LIMIT:
            break
    return kept


def scan_note(scanned: int, total: int, done: bool, errors: int, leaders: list[dict], last_error: str = "", enabled: bool = True) -> str:
    if not enabled:
        if scanned <= 0:
            return "Scanner is off."
        return f"Scanner is off. Scanned {scanned} of {total}."
    if total <= 0 and scanned <= 0:
        progress = "Daily scan has not started."
    elif done:
        progress = f"Scanned {scanned} of {total}."
    else:
        progress = f"Scanned {scanned} of {total}. The daily scan is still walking the catalog."
    if leaders:
        score = "Highest closed-bar scores. Not a forecast."
    else:
        score = "No market cleared the bar yet. Not a forecast."
    if last_error and not done:
        return f"{progress} {last_error}"
    extra = f" {errors} quotes did not answer." if errors else ""
    return f"{progress} {score}{extra}"


def symbol_rows(symbols: dict) -> list[dict]:
    rows: list[dict] = []
    for name, row in symbols.items():
        if not isinstance(row, dict):
            continue
        item = dict(row)
        item["symbol"] = str(name)
        rows.append(item)
    return rows


def scan_fields(lesson: dict, day: str) -> dict:
    return {
        "rule": str(lesson.get("rule") or ""),
        "seen": int(lesson.get("seen") or 0),
        "matched": int(lesson.get("matched") or 0),
        "as_of": str(lesson.get("as_of") or ""),
        "setup": "buy" if lesson.get("setup") == "buy" else "",
        "scanned_on": day,
    }


def _switch_path(scan_path: Path) -> Path:
    return scan_path.with_name("scan_switch.json")


def scan_is_on(scan_path: Path) -> bool:
    path = _switch_path(scan_path)
    if not path.is_file():
        return True
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return True
    if not isinstance(raw, dict) or "on" not in raw:
        return True
    return bool(raw.get("on"))


def remember_scan_switch(scan_path: Path, on: bool) -> None:
    _store(_switch_path(scan_path), {"on": bool(on)})


def scan_report(path: Path) -> dict:
    raw = _load_scan(path)
    rows = raw.get("rows") if isinstance(raw.get("rows"), dict) else {}
    leaders = rank_leaders(symbol_rows(rows))
    scanned = int(raw.get("cursor") or 0)
    total = int(raw.get("total") or 0)
    done = bool(raw.get("done"))
    errors = int(raw.get("errors") or 0)
    last_error = str(raw.get("last_error") or "")
    enabled = scan_is_on(path)
    return {
        "leaders": leaders,
        "rows": rows,
        "scanned": scanned,
        "total": total,
        "done": done,
        "errors": errors,
        "last_error": last_error,
        "on": enabled,
        "note": scan_note(scanned, total, done, errors, leaders, last_error, enabled),
    }


def allow_entry(symbol: str, picks: list[dict], bought_today: bool, buys_today: int = 0, scan_done: bool = True) -> str:
    """A new paper buy needs a green seat after the scan, with at most five new buys a day."""
    if not scan_done:
        return "The scan is still walking. Green signals come on when it finishes."
    if int(buys_today) >= PICK_LIMIT:
        return "Today already has five paper buys."
    names = {str(row.get("symbol") or "") for row in picks}
    if symbol not in names:
        return "This market is not in today's best."
    if bought_today:
        return "This market already has a paper buy today."
    return ""


def buys_on(path: Path, day: str) -> int:
    raw = _load_day(path)
    if str(raw.get("date") or "") != day:
        return 0
    return len({str(item) for item in list(raw.get("symbols") or []) if str(item)})


def bought_on(path: Path, symbol: str, day: str) -> bool:
    raw = _load_day(path)
    if str(raw.get("date") or "") != day:
        return False
    return symbol in [str(item) for item in list(raw.get("symbols") or [])]


def remember_day_buy(path: Path, symbol: str, day: str) -> None:
    raw = _load_day(path)
    if str(raw.get("date") or "") == day:
        symbols = [str(item) for item in list(raw.get("symbols") or [])]
    else:
        symbols = []
    if symbol not in symbols:
        symbols.append(symbol)
    _store(path, {"date": day, "symbols": symbols})


def choose(book: dict[str, dict[str, int]], default: str) -> tuple[str, dict[str, int]]:
    """Pick the reading with the highest next-close match rate.

    A reading needs at least eight closed bars and a rate above one half.
    Otherwise the desk keeps the default.
    """
    winner = default
    best_rate = -1.0
    best_seen = -1
    for name, row in book.items():
        seen = int(row.get("seen") or 0)
        matched = int(row.get("matched") or 0)
        if seen < MIN_SEEN:
            continue
        rate = matched / seen
        if rate <= 0.5:
            continue
        if rate > best_rate or (rate == best_rate and seen > best_seen):
            winner = name
            best_rate = rate
            best_seen = seen
    row = book.get(winner) or {"seen": 0, "matched": 0}
    return winner, {"seen": int(row.get("seen") or 0), "matched": int(row.get("matched") or 0)}


def fit(bars: list[Bar]) -> dict:
    count = len(bars)
    signals = _signals(bars) if count else {}
    book = {name: {"seen": 0, "matched": 0} for name in signals}
    choice: list[str] = []
    for index in range(count):
        rule, _row = choose(book, DEFAULT_RULE)
        choice.append(rule)
        if index < 1:
            continue
        earlier = index - 1
        move = bars[index].close - bars[earlier].close
        for name, (up, down) in signals.items():
            if up[earlier] and not down[earlier]:
                side = 1
            elif down[earlier] and not up[earlier]:
                side = -1
            else:
                continue
            book[name]["seen"] += 1
            if (side > 0 and move > 0) or (side < 0 and move < 0):
                book[name]["matched"] += 1
    rule, row = choose(book, DEFAULT_RULE)
    tmo_name, _tmo_row = choose(_family(book, "True momentum"), "True momentum 5/3 with the candle")
    squeeze_name, _squeeze_row = choose(_family(book, "Squeeze"), "Squeeze 20")
    average_name, _average_row = choose(_family(book, "Average"), "Average 34")
    tmo = _parse(tmo_name)
    squeeze_choice = _parse(squeeze_name)
    average = _parse(average_name)
    arrows: list[dict[str, str]] = []
    if signals:
        for index in range(max(0, count - 1)):
            up, down = signals[choice[index]]
            if up[index] and not down[index]:
                arrows.append({"date": bars[index].date, "side": "buy"})
            elif down[index] and not up[index]:
                arrows.append({"date": bars[index].date, "side": "sell"})
    seen = row["seen"]
    matched = row["matched"]
    return {
        "rule": rule,
        "seen": seen,
        "matched": matched,
        "calc": int(tmo.get("calc", 5)),
        "smooth": int(tmo.get("smooth", 3)),
        "squeeze": int(squeeze_choice.get("squeeze", 20)),
        "average": int(average.get("average", 34)),
        "candle": rule.endswith(" with the candle"),
        "arrows": arrows,
        "mood": mood(bars),
        "note": f"{matched} of {seen} next closes matched {rule}. Score of bars already printed. Not a forecast.",
    }


def startup_folder() -> Path | None:
    """The Windows sign-in folder. Empty on any other system."""
    if os.name != "nt":
        return None
    appdata = os.environ.get("APPDATA")
    if not appdata:
        return None
    return Path(appdata) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup"


def startup_script(python: Path, launch: Path) -> str:
    """Sign-in launch for the background score (no Learn console window).

    Uses start /B so Windows does not pop a blank Paper Trader Learn box.
    It does not change firewall, registry, or exclusions.
    """
    root = launch.parent
    return (
        "@echo off\r\n"
        f'cd /d "{root}"\r\n'
        f'start "" /B "{python}" "{launch}" learn\r\n'
    )


def write_startup(root: Path, folder: Path | None = None) -> Path | None:
    destination = folder if folder is not None else startup_folder()
    if destination is None:
        return None
    python = root / "runtime" / "python.exe"
    program = python if python.is_file() else Path(sys.executable)
    try:
        destination.mkdir(parents=True, exist_ok=True)
        hidden = destination / "Paper Trader Learn.vbs"
        if hidden.is_file():
            hidden.unlink()
        path = destination / "Paper Trader Learn.bat"
        path.write_text(startup_script(program, root / "launch.py"), encoding="utf-8")
    except OSError:
        return None
    return path


STARTUP_NAME = "Paper Trader Learn.bat"


def startup_present(folder: Path | None = None) -> bool:
    destination = folder if folder is not None else startup_folder()
    return destination is not None and (destination / STARTUP_NAME).is_file()


def remove_startup(folder: Path | None = None) -> bool:
    """Remove only the sign-in file this program wrote."""
    destination = folder if folder is not None else startup_folder()
    if destination is None:
        return False
    path = destination / STARTUP_NAME
    try:
        if path.is_file():
            body = path.read_text(encoding="utf-8", errors="ignore")
            # Ours: bat named Paper Trader Learn, runs launch.py learn (windowed or /B background).
            if "launch.py" in body and "learn" in body:
                path.unlink()
                return True
    except OSError:
        return False
    return False


def read_watch(path: Path) -> tuple[str, tuple[str, ...] | None]:
    if not path.is_file():
        return "", None
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return "", None
    if not isinstance(raw, dict):
        return "", None
    focus = raw.get("focus") if isinstance(raw.get("focus"), str) else ""
    if focus and not _SYMBOL.fullmatch(focus):
        focus = ""
    symbols = raw.get("symbols")
    if not isinstance(symbols, list):
        return focus, None
    cleaned: list[str] = []
    for symbol in symbols:
        if isinstance(symbol, str) and _SYMBOL.fullmatch(symbol) and symbol not in cleaned:
            cleaned.append(symbol)
        if len(cleaned) >= WATCH_LIMIT:
            break
    return focus, tuple(cleaned)


ADDON_WATCH_LIMIT = 16


def read_addon_watch(path: Path) -> tuple[str, ...]:
    """Extra symbols registered by desk add-ons, kept apart from the user's pins."""
    try:
        raw = json.loads((path.parent / "desk_state" / "k401_watch.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ()
    symbols = raw.get("symbols") if isinstance(raw, dict) else None
    if not isinstance(symbols, list):
        return ()
    cleaned = [s for s in symbols if isinstance(s, str) and _SYMBOL.fullmatch(s)]
    return tuple(dict.fromkeys(cleaned))[:ADDON_WATCH_LIMIT]


def write_watch(path: Path, focus: str, symbols: tuple[str, ...] | None) -> None:
    current_focus, current_symbols = read_watch(path)
    payload = {
        "focus": focus or current_focus or "BTC-USD",
        "symbols": list(symbols if symbols is not None else (current_symbols or ())),
    }
    _store(path, payload)


def remember_focus(path: Path, symbol: str) -> None:
    if not _SYMBOL.fullmatch(symbol or ""):
        return
    with _WATCH_LOCK:
        _focus, extra = read_watch(path)
        write_watch(path, symbol, extra)


def _process_event(symbol: str, rule: str, previous: str, tab: str, source: str) -> dict:
    return {
        "at": time.time(),
        "day": desk_day(),
        "symbol": symbol,
        "rule": rule,
        "previous": previous,
        "tab": str(tab or "")[:40],
        "source": str(source or "touch")[:24],
    }


def record_process_change(saved: dict, symbol: str, rule: str, previous: str, tab: str = "", source: str = "touch") -> dict | None:
    """Remember when the best closed-bar process for a market changes."""
    if not rule or rule == previous:
        return None
    event = _process_event(symbol, rule, previous, tab, source)
    history = list(saved.get("processes") or [])
    history.append(event)
    saved["processes"] = history[-200:]
    saved["last_process"] = event
    saved["last_process_at"] = event["at"]
    return event


def current_process(state_path: Path, symbol: str) -> str:
    """The latest learned process name for a market, if the book has one."""
    if not _SYMBOL.fullmatch(symbol or ""):
        return ""
    saved = _load(state_path)
    row = dict(saved.get("symbols") or {}).get(symbol) or {}
    return str(row.get("rule") or "")


def note_new_process(
    state_path: Path,
    symbol: str,
    rule: str,
    previous: str = "",
    tab: str = "",
    source: str = "desk",
) -> dict | None:
    """Record a new closed-bar process and keep the market's rule current."""
    if not rule or not _SYMBOL.fullmatch(symbol or ""):
        return None
    with _WATCH_LOCK:
        saved = _load(state_path)
        last = saved.get("last_process") if isinstance(saved.get("last_process"), dict) else None
        if last and last.get("symbol") == symbol and last.get("rule") == rule:
            event = last
        else:
            event = record_process_change(saved, symbol, rule, previous, tab=tab, source=source)
        rows = dict(saved.get("symbols") or {})
        row = dict(rows.get(symbol) or {})
        row["rule"] = rule
        rows[symbol] = row
        saved["symbols"] = rows
        saved["updated"] = time.time()
        _store(state_path, saved)
    return event


def stamp_process_on_fills(fills: list[dict], symbol: str, rule: str) -> int:
    """Update every paper fill for this market with the latest learned process."""
    if not rule or not symbol:
        return 0
    changed = 0
    for fill in fills:
        if not isinstance(fill, dict):
            continue
        if str(fill.get("symbol") or "") not in {"", symbol}:
            continue
        if fill.get("process") == rule:
            continue
        fill["process"] = rule
        changed += 1
    return changed


def record_fill_lesson(
    state_path: Path,
    symbol: str,
    side: str,
    price: float,
    *,
    reason: str = "",
    pnl: float = 0.0,
    bars: list[Bar] | None = None,
) -> dict:
    """Remember one paper buy/sell on closed bars so timing can get more precise.

    Uses only bars that have already printed. Paper only. Not a forecast.
    """
    if not _SYMBOL.fullmatch(symbol or ""):
        raise ValueError(f"Unknown market {symbol}. Search the list.")
    action = "buy" if str(side or "").lower() == "buy" else "sell"
    lesson = {"rule": "", "setup": "", "mood": {}, "seen": 0, "matched": 0, "as_of": ""}
    loaded = bars
    if loaded is None:
        try:
            loaded = quotes.load_bars(symbol, refresh=True)
        except (ValueError, OSError):
            try:
                loaded = quotes.load_bars(symbol, refresh=False)
            except (ValueError, OSError):
                loaded = []
    if loaded:
        try:
            lesson = score_row(loaded, symbol)
        except (ValueError, OSError, TypeError, IndexError):
            lesson = {"rule": "", "setup": "", "mood": {}, "seen": 0, "matched": 0, "as_of": ""}
    event = {
        "at": time.time(),
        "symbol": symbol,
        "side": action,
        "price": float(price or 0),
        "pnl": float(pnl or 0),
        "reason": str(reason or "")[:80],
        "as_of": lesson.get("as_of") or "",
        "rule": lesson.get("rule") or "",
        "setup": lesson.get("setup") or "",
        "mood": lesson.get("mood") or {},
        "seen": int(lesson.get("seen") or 0),
        "matched": int(lesson.get("matched") or 0),
    }
    with _WATCH_LOCK:
        saved = _load(state_path)
        history = list(saved.get("fills") or [])
        history.append(event)
        saved["fills"] = history[-200:]
        saved["last_fill"] = event
        saved["last_fill_at"] = event["at"]
        timing = dict(saved.get("timing") or {})
        key = action
        row = dict(timing.get(key) or {"count": 0, "wins": 0, "setup_buys": 0, "rules": {}})
        row["count"] = int(row.get("count") or 0) + 1
        if action == "sell" and float(pnl or 0) > 0:
            row["wins"] = int(row.get("wins") or 0) + 1
        if action == "buy" and str(lesson.get("setup") or "") == "buy":
            row["setup_buys"] = int(row.get("setup_buys") or 0) + 1
        rules = dict(row.get("rules") or {})
        rule = str(lesson.get("rule") or "")
        if rule:
            rules[rule] = int(rules.get(rule) or 0) + 1
        row["rules"] = rules
        row["last_as_of"] = event["as_of"]
        row["last_rule"] = rule
        timing[key] = row
        opens = dict(saved.get("open_fills") or {})
        closed = dict(timing.get("closed") or {"count": 0, "wins": 0, "losses": 0, "setup_wins": 0, "setup_losses": 0, "pnl": 0.0})
        rule_book = dict(timing.get("by_rule") or {})
        if action == "buy":
            opens[symbol] = {
                "setup": event["setup"],
                "rule": rule,
                "price": event["price"],
                "at": event["at"],
                "reason": event["reason"],
            }
        else:
            opened = opens.pop(symbol, None) if isinstance(opens.get(symbol), dict) else None
            closed["count"] = int(closed.get("count") or 0) + 1
            closed["pnl"] = round(float(closed.get("pnl") or 0) + float(pnl or 0), 4)
            won = float(pnl or 0) > 0
            if won:
                closed["wins"] = int(closed.get("wins") or 0) + 1
            else:
                closed["losses"] = int(closed.get("losses") or 0) + 1
            opened_setup = str((opened or {}).get("setup") or "")
            opened_rule = str((opened or {}).get("rule") or rule)
            if opened_setup == "buy" and won:
                closed["setup_wins"] = int(closed.get("setup_wins") or 0) + 1
            elif opened_setup == "buy":
                closed["setup_losses"] = int(closed.get("setup_losses") or 0) + 1
            if opened_rule:
                scored = dict(rule_book.get(opened_rule) or {"closed": 0, "wins": 0, "losses": 0, "pnl": 0.0})
                scored["closed"] = int(scored.get("closed") or 0) + 1
                scored["pnl"] = round(float(scored.get("pnl") or 0) + float(pnl or 0), 4)
                if won:
                    scored["wins"] = int(scored.get("wins") or 0) + 1
                else:
                    scored["losses"] = int(scored.get("losses") or 0) + 1
                rule_book[opened_rule] = scored
            event["opened_setup"] = opened_setup
            event["opened_rule"] = opened_rule
            saved["last_fill"] = event
        saved["open_fills"] = opens
        timing["closed"] = closed
        timing["by_rule"] = rule_book
        closed_n = int(closed.get("count") or 0)
        wins = int(closed.get("wins") or 0)
        losses = int(closed.get("losses") or 0)
        setup_wins = int(closed.get("setup_wins") or 0)
        setup_losses = int(closed.get("setup_losses") or 0)
        # After real closed paper trades, tighten the next Auto buy when results were weak
        # or when setup buys were the ones that closed green. One fill is not enough.
        hold_auto = closed_n >= 2 and losses > wins
        prefer_fire = hold_auto or (setup_wins > setup_losses and setup_wins > 0)
        timing["prefer_fire"] = prefer_fire
        timing["hold_auto"] = hold_auto
        if closed_n < 2:
            lesson_note = "Still gathering closed paper trades. "
        elif hold_auto:
            lesson_note = "Closed paper trades lost more than they won. Next Auto buy waits for a closed-bar buy setup. "
        elif prefer_fire:
            lesson_note = "Setup buys closed green more often. Prefer Ready · Aim · Fire. "
        else:
            lesson_note = "Closed paper trades are in the lesson book. "
        timing["note"] = (
            "Learned paper "
            + action
            + " on "
            + symbol
            + ". "
            + lesson_note
            + "Closed bars only. Not a forecast."
        )
        saved["timing"] = timing
        saved["updated"] = time.time()
        _store(state_path, saved)
    return {"fill": event, "timing": timing}


def touch_symbol(state_path: Path, symbol: str, bars: list[Bar] | None = None, tab: str = "") -> dict:
    """Score one market on closed bars now and merge it into the learn book.

    Used when the desk opens a tab or tests a strategy so that click feeds the
    scorer without waiting for the next background pass. Not a forecast.
    """
    if not _SYMBOL.fullmatch(symbol or ""):
        raise ValueError(f"Unknown market {symbol}. Search the list.")
    loaded = bars if bars is not None else quotes.load_bars(symbol, refresh=True)
    lesson = score_row(loaded, symbol)
    summary = {
        "rule": lesson["rule"],
        "seen": lesson["seen"],
        "matched": lesson["matched"],
        "average": lesson["average"],
        "squeeze": lesson["squeeze"],
        "calc": lesson["calc"],
        "smooth": lesson["smooth"],
        "candle": lesson["candle"],
        "mood": lesson["mood"],
        "as_of": lesson["as_of"],
        "setup": lesson["setup"],
        "tab": str(tab or "")[:40],
    }
    with _WATCH_LOCK:
        saved = _load(state_path)
        symbols = dict(saved.get("symbols") or {})
        previous = str((symbols.get(symbol) or {}).get("rule") or "")
        event = record_process_change(saved, symbol, str(summary["rule"] or ""), previous, tab=tab, source="touch")
        symbols[symbol] = summary
        saved["version"] = 1
        saved["passes"] = int(saved.get("passes") or 0) + 1
        saved["last_error"] = ""
        saved["last_symbol"] = symbol
        saved["updated"] = time.time()
        saved["symbols"] = symbols
        saved["last_touch"] = desk_day()
        saved["last_touch_at"] = time.time()
        saved["last_touch_tab"] = str(tab or "")[:40]
        saved["last_touch_symbol"] = symbol
        _store(state_path, saved)
    summary["previous_rule"] = previous
    summary["new_process"] = bool(event)
    if event:
        summary["process_event"] = event
    return summary


def remember_symbols(path: Path, symbols: list) -> None:
    cleaned: list[str] = []
    for symbol in list(symbols or []):
        if not isinstance(symbol, str) or not _SYMBOL.fullmatch(symbol):
            continue
        if symbol not in cleaned:
            cleaned.append(symbol)
        if len(cleaned) >= WATCH_LIMIT:
            break
    with _WATCH_LOCK:
        focus, _extra = read_watch(path)
        write_watch(path, focus, tuple(cleaned))


def _prepare_lock_file(fd: int) -> None:
    if os.lseek(fd, 0, os.SEEK_END) < 1:
        os.write(fd, b"\0")


def _try_lock(fd: int) -> bool:
    try:
        if os.name == "nt":
            import msvcrt

            os.lseek(fd, 0, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
            return True
        import fcntl

        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return True
    except OSError:
        return False


def _unlock(fd: int) -> None:
    try:
        if os.name == "nt":
            import msvcrt

            os.lseek(fd, 0, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
            return
        import fcntl

        fcntl.flock(fd, fcntl.LOCK_UN)
    except OSError:
        return


def _write_pid(fd: int, pid: int) -> None:
    os.lseek(fd, 1, os.SEEK_SET)
    os.write(fd, f"{pid}\n".encode("ascii"))


def _read_pid(fd: int) -> int | None:
    try:
        os.lseek(fd, 1, os.SEEK_SET)
        raw = os.read(fd, 32)
        return int(raw.split()[0])
    except (OSError, ValueError, IndexError):
        return None


def lock_holder(lock_path: Path) -> int | None:
    """The scorer's process id while its lock is held. None when it is not running."""
    if not lock_path.is_file():
        return None
    try:
        fd = os.open(str(lock_path), os.O_RDWR)
    except OSError:
        return None
    try:
        _prepare_lock_file(fd)
        if _try_lock(fd):
            _unlock(fd)
            return None
        return _read_pid(fd)
    finally:
        os.close(fd)


def _fresh(saved: dict, now: float) -> bool:
    try:
        updated = float(saved.get("updated") or 0)
    except (TypeError, ValueError):
        return False
    if updated <= 0:
        return False
    return (now - updated) <= STALE_SECONDS


def learner_healthy(state_path: Path, now: float | None = None) -> bool:
    holder = lock_holder(state_path.with_name("learn.lock"))
    if not holder:
        return False
    saved = _load(state_path)
    try:
        pid = int(saved.get("pid") or 0)
    except (TypeError, ValueError):
        return False
    return holder == pid and _fresh(saved, time.time() if now is None else now)


def learning_report(state_path: Path, *, expect: bool, now: float | None = None) -> dict[str, str | bool]:
    """Green only while the scorer process is alive and its heartbeat is fresh."""
    saved = _load(state_path)
    moment = time.time() if now is None else now
    holder = lock_holder(state_path.with_name("learn.lock"))
    fresh = _fresh(saved, moment)
    try:
        pid = int(saved.get("pid") or 0)
    except (TypeError, ValueError):
        pid = 0
    running = bool(holder) and holder == pid and fresh
    error = str(saved.get("last_error") or "")
    symbol = str(saved.get("last_symbol") or "")
    passes = int(saved.get("passes") or 0)
    row = dict((saved.get("symbols") or {}).get(symbol) or {})
    awake = awake_note(str(saved.get("awake") or ""))
    if running and error:
        return {"ok": False, "running": True, "detail": error}
    if running and passes < 1:
        return {"ok": True, "running": True, "detail": "Bot on · learning all desk pages on closed bars" + awake}
    if running:
        tone = row.get("mood") or {}
        label = str(tone.get("label") or "")
        score = tone.get("score")
        mood_bit = f" · {label} {score}" if label and score is not None and label != "Waiting" else ""
        return {
            "ok": True,
            "running": True,
            "detail": (
                f"Bot on · All day, all week · every desk section · Watching {symbol}{mood_bit}{awake}. "
                "Continuous closed-bar lessons, Daily scan, classic strategies, fill timing, and all scrolled-away pages keep going while this score process runs. New shipped pages/strategies auto-join."
            ),
        }
    if holder and not fresh:
        return {"ok": False, "running": False, "detail": "Bot score stopped answering"}
    if expect and error:
        return {"ok": False, "running": False, "detail": error}
    if expect:
        return {
            "ok": False,
            "running": False,
            "detail": "Bot score is not running. Open Paper Trader (or tick Start the score under Windows extras) to turn continuous background learning on.",
        }
    return {
        "ok": True,
        "running": False,
        "detail": (
            "Bot off for background learning. Open the desk to start the score, or tick Start the score under Windows extras for sign-in. "
            "While the bot score is on, closed pages still get lessons, scan, strategies, and timing after that window closes. "
            "Phone/browser alone cannot keep that process alive."
        ),
    }


def book_view(state_path: Path, *, expect: bool) -> dict:
    saved = _load(state_path)
    report = learning_report(state_path, expect=expect)
    last_process = saved.get("last_process") if isinstance(saved.get("last_process"), dict) else None
    return {
        "running": bool(report["running"]),
        "passes": int(saved.get("passes") or 0),
        "last_symbol": str(saved.get("last_symbol") or ""),
        "last_error": str(saved.get("last_error") or ""),
        "symbols": json.loads(json.dumps(saved.get("symbols") or {})),
        "ok": bool(report["ok"]),
        "detail": str(report["detail"]),
        "last_process": json.loads(json.dumps(last_process)) if last_process else None,
        "last_process_at": float(saved.get("last_process_at") or 0),
        "processes": json.loads(json.dumps(list(saved.get("processes") or [])[-20:])),
        "last_fill": json.loads(json.dumps(saved.get("last_fill"))) if isinstance(saved.get("last_fill"), dict) else None,
        "timing": json.loads(json.dumps(saved.get("timing") or {})),
        "fills": json.loads(json.dumps(list(saved.get("fills") or [])[-20:])),
        "strategies": json.loads(json.dumps(saved.get("strategies") or {})),
        "pages": json.loads(json.dumps(saved.get("pages") or {})),
        "desk_pages": json.loads(json.dumps(saved.get("desk_pages") or [{"id": key, "label": label} for key, label in desk_pages()])),
        "last_page": str(saved.get("last_page") or ""),
        "bot_on": bool(report["running"]),
    }


STOP_FLAG = "learn_stop.flag"


def end_learner_pid(pid: int) -> None:
    """Force-end one Bot score process on Windows after a polite close failed."""
    if pid <= 0 or pid == os.getpid():
        return
    if os.name == "nt":
        flags = int(getattr(subprocess, "CREATE_NO_WINDOW", 0))
        try:
            subprocess.run(
                ["taskkill", "/PID", str(pid), "/T", "/F"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                stdin=subprocess.DEVNULL,
                check=False,
                creationflags=flags,
            )
            return
        except OSError:
            pass
    try:
        os.kill(pid, 9)
    except OSError:
        return


def stop_learner(state_path: Path, killer=None) -> int | None:
    """Ask the scorer recorded in this folder to close itself. It never ends another program.

    A request file is left next to the lock. The scorer checks for it every second and
    exits on its own. A killer is only used when a caller passes one in.
    """
    lock_path = state_path.with_name("learn.lock")
    pid = lock_holder(lock_path)
    if not pid or pid == os.getpid():
        return None
    flag = state_path.with_name(STOP_FLAG)
    try:
        flag.write_text("close\n", encoding="utf-8")
    except OSError:
        return pid
    deadline = time.monotonic() + 8
    while time.monotonic() < deadline:
        if lock_holder(lock_path) != pid:
            flag.unlink(missing_ok=True)
            return pid
        time.sleep(0.1)
    if killer is not None:
        killer(pid)
    flag.unlink(missing_ok=True)
    return pid


def ask_learners_to_close(home: Path, source: Path | None = None, killer=None) -> list[int]:
    from paper_trader.install import desk_folders

    folders = list(desk_folders(home))
    if source is not None:
        folders.append(source)
    stopped: list[int] = []
    seen: set[Path] = set()
    for folder in folders:
        resolved = folder.resolve()
        if resolved in seen:
            continue
        seen.add(resolved)
        pid = stop_learner(resolved / "learn_state.json", killer=killer)
        if pid:
            stopped.append(pid)
    return stopped


def learner_command(root: Path, windows: bool | None = None) -> list[str]:
    """Background score command. No console window — learn runs quietly."""
    python = root / "runtime" / "python.exe"
    program = str(python if python.is_file() else Path(sys.executable))
    launch = str(root / "launch.py")
    # Same argv on Windows and elsewhere; spawn_learner hides the Windows console.
    _ = windows
    return [program, launch, "learn"]


def _learner_creation_flags() -> int:
    """Hide the Windows console so Learn stays in the background."""
    if os.name != "nt":
        return 0
    return int(getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000))


def spawn_learner(root: Path) -> None:
    command = learner_command(root)
    options: dict = {
        "cwd": str(root),
        "stdin": subprocess.DEVNULL,
        "stdout": subprocess.DEVNULL,
        "stderr": subprocess.DEVNULL,
        "close_fds": True,
    }
    flags = _learner_creation_flags()
    if flags:
        options["creationflags"] = flags
    elif os.name != "nt":
        options["start_new_session"] = True
    subprocess.Popen(command, **options)


def _learner_covers_desk(state_path: Path) -> bool:
    """True when the running score already lists every current desk page."""
    saved = _load(state_path)
    try:
        passes = int(saved.get("passes") or 0)
    except (TypeError, ValueError):
        passes = 0
    rows = saved.get("desk_pages") if isinstance(saved.get("desk_pages"), list) else []
    # A score that has only beaten, and has not finished a pass, has not written pages yet.
    if passes < 1 and not rows:
        return True
    have = {str(row.get("id") or "") for row in rows if isinstance(row, dict)}
    want = {key for key, _label in desk_pages()}
    return bool(want) and want.issubset(have)


def ensure_learner(root: Path, state_path: Path, spawn=None, wait: float = 2.0) -> bool:
    """Start the scorer when it is not already running. Leave a live one alone."""
    if learner_healthy(state_path) and _learner_covers_desk(state_path):
        return True
    if learner_healthy(state_path) and not _learner_covers_desk(state_path):
        stop_learner(state_path, killer=end_learner_pid)
    if lock_holder(state_path.with_name("learn.lock")):
        return False
    start = spawn or (lambda: spawn_learner(root))
    try:
        start()
    except OSError:
        return False
    deadline = time.monotonic() + wait
    while time.monotonic() < deadline:
        if learner_healthy(state_path):
            return True
        time.sleep(0.05)
    return learner_healthy(state_path)


def _console(message: str) -> None:
    """One short line for the Paper Trader Learn window. Keep it readable."""
    try:
        print(str(message or "").replace("\n", " ").strip()[:160], flush=True)
    except OSError:
        return


def learn_banner_lines() -> tuple[str, ...]:
    """Short lines if Learn is started in a console (normal spawn stays hidden)."""
    return (
        "Paper Trader Learn · background score",
        "Closed-bar lessons · hourly full page sweep on the desk.",
        "Live locked · paper only · not a forecast.",
        "No Learn box needed — this process can stay hidden.",
        "",
    )


def run_learner(state_path: Path) -> int:
    watcher = Watcher(state_path)
    if not watcher.acquire():
        _console("Paper Trader Learn · already running in another window.")
        return 0
    try:
        watcher.run_forever()
    except KeyboardInterrupt:
        return 0
    finally:
        watcher.release()
    return 0


class Watcher:
    """Score a small book of markets until this process is stopped."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.watch_path = path.with_name("learn_watch.json")
        self.scan_path = path.with_name("scan_state.json")
        self.lock_path = path.with_name("learn.lock")
        self.stop_path = path.with_name(STOP_FLAG)
        self._names_day = ""
        self._names_list: list[str] = []
        self._scan = _load_scan(self.scan_path)
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._focus = "BTC-USD"
        self._extra: tuple[str, ...] = ()
        self._saved = _load(path)
        self._lock_fd: int | None = None
        self._kernel = _kernel()
        self._awake = ""
        self._said_pass = -1

    def acquire(self) -> bool:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(str(self.lock_path), os.O_RDWR | os.O_CREAT, 0o644)
        _prepare_lock_file(fd)
        if not _try_lock(fd):
            os.close(fd)
            return False
        _write_pid(fd, os.getpid())
        self._lock_fd = fd
        self.stop_path.unlink(missing_ok=True)
        return True

    def release(self) -> None:
        hold_awake(False, self._kernel)
        self._awake = ""
        with self._lock:
            self._saved["awake"] = ""
            if int(self._saved.get("pid") or 0) == os.getpid():
                self._saved["pid"] = 0
                self._saved["updated"] = time.time()
                _store(self.path, self._saved)
        if self._lock_fd is None:
            return
        _unlock(self._lock_fd)
        os.close(self._lock_fd)
        self._lock_fd = None

    def run_forever(self) -> None:
        for line in learn_banner_lines():
            _console(line)
        self._beat()
        self._loop()

    def _beat(self) -> None:
        with self._lock:
            self._saved["pid"] = os.getpid()
            self._saved["updated"] = time.time()
            self._saved["awake"] = self._awake
            _store(self.path, self._saved)

    def _heartbeat(self) -> None:
        """Short pass line so the Learn window never looks empty or floods."""
        with self._lock:
            passes = int(self._saved.get("passes") or 0)
            focus = str(self._focus or self._saved.get("last_symbol") or "markets")
        if passes == self._said_pass:
            return
        if passes > 1 and passes % 12 != 0:
            return
        self._said_pass = passes
        _console("Bot on · pass " + str(passes) + " · watching " + focus)

    def _keep_awake(self) -> None:
        if self._kernel is None:
            return
        try:
            self._awake = awake_state(self._kernel)
        except (OSError, ValueError, AttributeError):
            self._awake = ""

    def _nap(self, seconds: float) -> bool:
        """Wait in short slices so a close request is noticed within a second."""
        end = time.monotonic() + max(0.0, seconds)
        while time.monotonic() < end:
            if self.stop_path.exists():
                self._stop.set()
            if self._stop.wait(min(1.0, max(0.0, end - time.monotonic()))):
                return True
        return self._stop.is_set()

    def _loop(self) -> None:
        while not self._stop.is_set():
            if self.stop_path.exists():
                self._stop.set()
                return
            self._keep_awake()
            self._pass()
            if self._stop.is_set():
                return
            # Stay continuous: short gaps while warming the watch, then keep a tight INTERVAL.
            warm = int(self._saved.get("passes") or 0) <= max(len(WATCH) * 2, 24)
            gap = 1.2 if warm else INTERVAL
            self._scan_until(time.monotonic() + gap)

    def _pass(self) -> None:
        try:
            self._once()
        except (OSError, ValueError) as exc:
            self._fail(str(exc) or "The quote feed did not answer.")
        except Exception as exc:
            self._fail(str(exc) or "The score stopped on this market.")

    def _targets(self) -> tuple[str, tuple[str, ...], int]:
        focus, extra = read_watch(self.watch_path)
        with self._lock:
            if focus:
                self._focus = focus
            if extra is not None:
                self._extra = extra
            cursor = int(self._saved.get("cursor") or 0)
            return self._focus, self._extra, cursor

    def _once(self) -> None:
        focus, extra, cursor = self._targets()
        queue = list(WATCH)
        for symbol in (focus,) + extra + read_addon_watch(self.watch_path):
            if symbol and symbol not in queue:
                queue.append(symbol)
        # Keep learning top Daily scan names even when those desk pages are closed.
        try:
            scan_rows = symbol_rows(dict((self._scan or {}).get("rows") or {}))
            for item in rank_leaders(scan_rows)[:SCAN_LIMIT]:
                name = str(item.get("symbol") or "")
                if name and name not in queue:
                    queue.append(name)
        except (TypeError, ValueError, AttributeError):
            pass
        if not queue:
            return
        # Continuous learner: score a small batch each pass so new names keep rotating in.
        batch = max(1, int(PASS_BATCH))
        last_symbol = ""
        page_list = desk_pages()
        with self._lock:
            symbols = dict(self._saved.get("symbols") or {})
            boards = dict(self._saved.get("strategies") or {})
            pages = dict(self._saved.get("pages") or {})
            page_cursor = int(self._saved.get("page_cursor") or 0)
            passes = int(self._saved.get("passes") or 0)
            next_cursor = cursor
        for step in range(batch):
            symbol = queue[(cursor + step) % len(queue)]
            try:
                bars = quotes.load_bars(symbol, refresh=True)
                lesson = score_row(bars, symbol)
                board = strategy_snapshot(closed_bars(bars, symbol))
            except ValueError as exc:
                self._fail(str(exc), symbol, cursor + step + 1)
                return
            summary = {
                "rule": lesson["rule"],
                "seen": lesson["seen"],
                "matched": lesson["matched"],
                "average": lesson["average"],
                "squeeze": lesson["squeeze"],
                "calc": lesson["calc"],
                "smooth": lesson["smooth"],
                "candle": lesson["candle"],
                "mood": lesson["mood"],
                "as_of": lesson["as_of"],
                "setup": lesson["setup"],
                "strategies": board,
            }
            with self._lock:
                previous = str((symbols.get(symbol) or {}).get("rule") or "")
                record_process_change(self._saved, symbol, str(summary["rule"] or ""), previous, tab="learner", source="learner")
                symbols[symbol] = summary
                boards[symbol] = board
                # Warm every registered desk page for this market (scrolled-away tabs included).
                for page_id, _label in page_list:
                    pages[page_id] = page_snapshot(
                        page_id,
                        symbol=symbol,
                        lesson=lesson,
                        board=board,
                        scan=self._scan,
                        timing=dict(self._saved.get("timing") or {}),
                    )
                if page_list:
                    page_cursor = (page_cursor + 1) % len(page_list)
                passes += 1
                next_cursor = cursor + step + 1
                last_symbol = symbol
        with self._lock:
            self._saved = {
                "version": 1,
                "passes": passes,
                "cursor": next_cursor,
                "page_cursor": page_cursor,
                "last_error": "",
                "last_symbol": last_symbol,
                "last_page": page_list[page_cursor - 1][0] if page_list else "",
                "pid": os.getpid(),
                "updated": time.time(),
                "awake": self._awake,
                "symbols": symbols,
                "strategies": boards,
                "pages": pages,
                "desk_pages": [{"id": key, "label": label} for key, label in page_list],
                "processes": list(self._saved.get("processes") or []),
                "last_process": self._saved.get("last_process"),
                "last_process_at": self._saved.get("last_process_at"),
                "fills": list(self._saved.get("fills") or []),
                "last_fill": self._saved.get("last_fill"),
                "last_fill_at": self._saved.get("last_fill_at"),
                "timing": dict(self._saved.get("timing") or {}),
            }
            _store(self.path, self._saved)
        self._heartbeat()

    def _catalog_names(self) -> list[str]:
        day = desk_day()
        if self._names_day != day or not self._names_list:
            from paper_trader.samples import all_symbols

            self._names_list = all_symbols()
            self._names_day = day
        return self._names_list

    def _scan_until(self, deadline: float) -> None:
        while time.monotonic() < deadline and not self._stop.is_set():
            if self._scan_finished():
                return
            pause = self._scan_one()
            if self._nap(pause):
                return

    def _scan_finished(self) -> bool:
        raw = self._scan
        return bool(raw.get("done")) and str(raw.get("day") or "") == desk_day()

    def _scan_one(self) -> float:
        """Score the next catalog market. Returns how long to wait before the next one."""
        if not scan_is_on(self.scan_path):
            return 2.0
        day = desk_day()
        names = self._catalog_names()
        total = len(names)
        raw = self._scan
        if str(raw.get("day") or "") != day:
            raw = _empty_scan(day)
        cursor = int(raw.get("cursor") or 0)
        if total < 1 or cursor >= total:
            raw["done"] = True
            raw["day"] = day
            raw["total"] = total
            raw["cursor"] = cursor
            raw["updated"] = time.time()
            self._scan = raw
            _store(self.scan_path, raw)
            self._beat()
            return SCAN_PAUSE
        symbol = names[cursor]
        row = None
        stall = False
        message = ""
        try:
            bars = quotes.load_bars(symbol, refresh=False)
            row = scan_fields(score_row(bars, symbol), day)
        except ValueError as exc:
            message = str(exc) or "The quote feed did not answer."
            stall = "did not answer" in message or "unexpected response" in message
        if stall:
            raw["last_error"] = message
            raw["total"] = total
            raw["updated"] = time.time()
            raw["day"] = day
            self._scan = raw
            _store(self.scan_path, raw)
            self._beat()
            return 5.0
        rows = dict(raw.get("rows") or {})
        if row:
            rows[symbol] = row
            raw["last_error"] = ""
        else:
            raw["errors"] = int(raw.get("errors") or 0) + 1
            raw["last_error"] = ""
        raw["rows"] = rows
        raw["cursor"] = cursor + 1
        raw["total"] = total
        raw["done"] = raw["cursor"] >= total
        raw["day"] = day
        raw["updated"] = time.time()
        self._scan = raw
        if raw["done"] or raw["cursor"] <= 5 or raw["cursor"] % 25 == 0:
            _store(self.scan_path, raw)
        if raw["done"]:
            # Keep the all-day scorer on today's top scan names after the desk closes.
            board = symbol_rows(rows)
            top = [str(item.get("symbol") or "") for item in rank_leaders(board)[:SCAN_LIMIT] if item.get("symbol")]
            if top:
                remember_symbols(self.watch_path, top)
        self._beat()
        return SCAN_PAUSE

    def _fail(self, message: str, symbol: str | None = None, cursor: int | None = None) -> None:
        with self._lock:
            self._saved["last_error"] = message
            self._saved["pid"] = os.getpid()
            self._saved["updated"] = time.time()
            if symbol:
                self._saved["last_symbol"] = symbol
            if cursor is not None:
                self._saved["cursor"] = cursor
            _store(self.path, self._saved)


def _family(book: dict[str, dict[str, int]], prefix: str) -> dict[str, dict[str, int]]:
    return {name: row for name, row in book.items() if name.startswith(prefix)}


def _parse(name: str) -> dict[str, int | bool]:
    candle = name.endswith(" with the candle")
    parts = name.split()
    if name.startswith("True momentum") and len(parts) >= 3 and "/" in parts[2]:
        calc, smooth = parts[2].split("/")
        return {"calc": int(calc), "smooth": int(smooth), "candle": candle}
    if name.startswith("Squeeze") and len(parts) >= 2 and parts[1].isdigit():
        return {"squeeze": int(parts[1]), "candle": candle}
    if name.startswith("Average") and len(parts) >= 2 and parts[1].isdigit():
        return {"average": int(parts[1]), "candle": candle}
    return {"candle": candle}


def _ema(values: list[float], length: int) -> list[float]:
    alpha = 2.0 / (length + 1.0)
    out: list[float] = []
    previous: float | None = None
    for value in values:
        previous = value if previous is None else value * alpha + previous * (1.0 - alpha)
        out.append(previous)
    return out


def _tmo(bars: list[Bar], length: int, calc: int, smooth: int) -> tuple[list[bool], list[bool]]:
    count = len(bars)
    data: list[float] = []
    for index, bar in enumerate(bars):
        score = 0
        for back in range(length):
            open_ = bars[max(0, index - back)].open
            if bar.close > open_:
                score += 1
            elif bar.close < open_:
                score -= 1
        data.append(float(score))
    main = _ema(_ema(data, calc), smooth)
    signal = _ema(main, smooth)
    up = [False] * count
    down = [False] * count
    for index in range(2, count):
        if main[index - 1] > signal[index - 1] and main[index - 2] <= signal[index - 2]:
            up[index - 1] = True
        if main[index - 1] < signal[index - 1] and main[index - 2] >= signal[index - 2]:
            down[index - 1] = True
    return up, down


def _average_marks(bars: list[Bar], length: int) -> tuple[list[bool], list[bool]]:
    highs = _ema([bar.high for bar in bars], length)
    lows = _ema([bar.low for bar in bars], length)
    up = [False] * len(bars)
    down = [False] * len(bars)
    for index in range(1, len(bars)):
        if bars[index].close > highs[index] and bars[index - 1].close <= highs[index - 1]:
            up[index] = True
        if bars[index].close < lows[index] and bars[index - 1].close >= lows[index - 1]:
            down[index] = True
    return up, down


def _squeeze_marks(bars: list[Bar], length: int) -> tuple[list[bool], list[bool]]:
    state = squeeze([bar.high for bar in bars], [bar.low for bar in bars], [bar.close for bar in bars], length)
    momentum = state["momentum"]
    level = state["level"]
    up = [False] * len(bars)
    down = [False] * len(bars)
    for index in range(1, len(bars)):
        now = momentum[index]
        previous = momentum[index - 1]
        if now is None or previous is None:
            continue
        released = level[index - 1] > 0 and level[index] == 0
        if released and now > 0 and now > previous:
            up[index] = True
        if previous >= 0 and now < 0:
            down[index] = True
        elif released and now < 0 and now < previous:
            down[index] = True
    return up, down


def _with_candle(up: list[bool], down: list[bool], bars: list[Bar]) -> tuple[list[bool], list[bool]]:
    filtered_up: list[bool] = []
    filtered_down: list[bool] = []
    for index, bar in enumerate(bars):
        green = bar.close >= bar.open
        filtered_up.append(bool(up[index] and green))
        filtered_down.append(bool(down[index] and not green))
    return filtered_up, filtered_down


def _signals(bars: list[Bar]) -> dict[str, tuple[list[bool], list[bool]]]:
    signals: dict[str, tuple[list[bool], list[bool]]] = {}

    def add(name: str, pair: tuple[list[bool], list[bool]]) -> None:
        signals[name] = pair

    base_up, base_down = _tmo(bars, 14, 5, 3)
    add("True momentum 5/3", (base_up, base_down))
    add("True momentum 5/3 with the candle", _with_candle(base_up, base_down, bars))
    for calc in (3, 5, 8):
        for smooth in (2, 3, 5):
            if calc == 5 and smooth == 3:
                continue
            up, down = _tmo(bars, 14, calc, smooth)
            name = f"True momentum {calc}/{smooth}"
            add(name, (up, down))
            add(name + " with the candle", _with_candle(up, down, bars))
    for length in (20, 14, 30):
        up, down = _squeeze_marks(bars, length)
        name = f"Squeeze {length}"
        add(name, (up, down))
        add(name + " with the candle", _with_candle(up, down, bars))
    for length in (34, 21, 55):
        up, down = _average_marks(bars, length)
        name = f"Average {length}"
        add(name, (up, down))
        add(name + " with the candle", _with_candle(up, down, bars))
    return signals


def _empty_scan(day: str) -> dict:
    return {
        "day": day,
        "cursor": 0,
        "total": 0,
        "done": False,
        "errors": 0,
        "last_error": "",
        "updated": 0,
        "rows": {},
    }


def _load_scan(path: Path) -> dict:
    if not path.is_file():
        return _empty_scan("")
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return _empty_scan("")
    if not isinstance(raw, dict):
        return _empty_scan("")
    if not isinstance(raw.get("rows"), dict):
        raw["rows"] = {}
    return raw


def _load_day(path: Path) -> dict:
    if not path.is_file():
        return {"date": "", "symbols": []}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"date": "", "symbols": []}
    if not isinstance(raw, dict):
        return {"date": "", "symbols": []}
    return raw


def _load(path: Path) -> dict:
    if not path.is_file():
        return _empty_book()
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return _empty_book()
    if not isinstance(raw, dict):
        return _empty_book()
    raw.setdefault("symbols", {})
    raw.setdefault("passes", 0)
    raw.setdefault("cursor", 0)
    raw.setdefault("last_error", "")
    raw.setdefault("last_symbol", "")
    raw.setdefault("pid", 0)
    raw.setdefault("updated", 0)
    return raw


def _empty_book() -> dict:
    return {
        "version": 1,
        "passes": 0,
        "cursor": 0,
        "last_error": "",
        "last_symbol": "",
        "pid": 0,
        "updated": 0,
        "symbols": {},
    }


def _json_safe(value):
    """Strip NaN/±Inf before disk or wire JSON (Windows desk must never raise)."""
    import math

    if isinstance(value, float):
        if math.isnan(value) or math.isinf(value):
            return None
        return value
    if isinstance(value, dict):
        return {str(k): _json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(v) for v in value]
    return value


def _store(path: Path, payload: dict) -> None:
    """Atomic write with Windows-safe fallback when .tmp replace races antivirus."""
    import os
    import time

    path.parent.mkdir(parents=True, exist_ok=True)
    clean = _json_safe(payload)
    text = json.dumps(clean, indent=2, allow_nan=False) + "\n"
    temporary = path.with_suffix(path.suffix + f".{os.getpid()}.tmp")
    temporary.write_text(text, encoding="utf-8")
    last_exc: Exception | None = None
    for attempt in range(6):
        try:
            os.replace(temporary, path)
            return
        except FileNotFoundError as exc:
            # AV / indexer deleted the tmp mid-flight — rewrite and retry.
            last_exc = exc
            try:
                temporary.write_text(text, encoding="utf-8")
            except OSError:
                pass
            time.sleep(0.05 * (attempt + 1))
        except PermissionError as exc:
            last_exc = exc
            time.sleep(0.05 * (attempt + 1))
        except OSError as exc:
            last_exc = exc
            time.sleep(0.05 * (attempt + 1))
    # Last resort: direct write (still better than crashing the desk).
    try:
        path.write_text(text, encoding="utf-8")
        try:
            temporary.unlink(missing_ok=True)
        except OSError:
            pass
        return
    except OSError:
        try:
            temporary.unlink(missing_ok=True)
        except OSError:
            pass
        if last_exc:
            raise last_exc
        raise

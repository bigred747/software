"""Phase C — Multi-asset PAPER simulation helpers.

Futures · Options · Equities · ETFs for paper fills only.
Never places broker orders. Live stays LOCKED.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from typing import Any

# Windows embeddable Python has no tzdata — use bundled zone files (see zones.py).
from paper_trader.zones import zone

DENVER = zone("America/Denver")

# PAPER-ONLY approximate margin (USD per contract). Not broker truth.
FUTURE_SPECS: dict[str, dict[str, Any]] = {
    "/ES": {
        "name": "E-mini S&P 500",
        "tick_size": 0.25,
        "tick_value": 12.50,
        "point_mult": 50.0,
        "initial_margin": 15000.0,
        "maint_margin": 13600.0,
        "session": "Globex 24/5 · maintenance ~16:00–17:00 CT",
        "micro": False,
    },
    "/MES": {
        "name": "Micro E-mini S&P 500",
        "tick_size": 0.25,
        "tick_value": 1.25,
        "point_mult": 5.0,
        "initial_margin": 1500.0,
        "maint_margin": 1360.0,
        "session": "Globex 24/5 · maintenance ~16:00–17:00 CT",
        "micro": True,
    },
    "/NQ": {
        "name": "E-mini Nasdaq-100",
        "tick_size": 0.25,
        "tick_value": 5.0,
        "point_mult": 20.0,
        "initial_margin": 20000.0,
        "maint_margin": 18000.0,
        "session": "Globex 24/5 · maintenance ~16:00–17:00 CT",
        "micro": False,
    },
    "/MNQ": {
        "name": "Micro E-mini Nasdaq-100",
        "tick_size": 0.25,
        "tick_value": 0.50,
        "point_mult": 2.0,
        "initial_margin": 2000.0,
        "maint_margin": 1800.0,
        "session": "Globex 24/5 · maintenance ~16:00–17:00 CT",
        "micro": True,
    },
    "/RTY": {
        "name": "E-mini Russell 2000",
        "tick_size": 0.10,
        "tick_value": 5.0,
        "point_mult": 50.0,
        "initial_margin": 8000.0,
        "maint_margin": 7200.0,
        "session": "Globex 24/5 · maintenance ~16:00–17:00 CT",
        "micro": False,
    },
    "/M2K": {
        "name": "Micro E-mini Russell 2000",
        "tick_size": 0.10,
        "tick_value": 0.50,
        "point_mult": 5.0,
        "initial_margin": 800.0,
        "maint_margin": 720.0,
        "session": "Globex 24/5 · maintenance ~16:00–17:00 CT",
        "micro": True,
    },
    "/YM": {
        "name": "E-mini Dow",
        "tick_size": 1.0,
        "tick_value": 5.0,
        "point_mult": 5.0,
        "initial_margin": 10000.0,
        "maint_margin": 9000.0,
        "session": "Globex 24/5 · maintenance ~16:00–17:00 CT",
        "micro": False,
    },
    "/MYM": {
        "name": "Micro E-mini Dow",
        "tick_size": 1.0,
        "tick_value": 0.50,
        "point_mult": 0.5,
        "initial_margin": 1000.0,
        "maint_margin": 900.0,
        "session": "Globex 24/5 · maintenance ~16:00–17:00 CT",
        "micro": True,
    },
    "/CL": {
        "name": "Crude Oil",
        "tick_size": 0.01,
        "tick_value": 10.0,
        "point_mult": 1000.0,
        "initial_margin": 7000.0,
        "maint_margin": 6400.0,
        "session": "Globex almost 24/5 · daily break ~16:00–17:00 CT",
        "micro": False,
    },
    "/GC": {
        "name": "Gold",
        "tick_size": 0.10,
        "tick_value": 10.0,
        "point_mult": 100.0,
        "initial_margin": 11000.0,
        "maint_margin": 10000.0,
        "session": "Globex almost 24/5 · daily break ~16:00–17:00 CT",
        "micro": False,
    },
}


@dataclass(frozen=True)
class AssetClass:
    kind: str  # equity | etf | future | option
    root: str
    detail: str


def _norm(symbol: str) -> str:
    return str(symbol or "").strip().upper()


def classify_symbol(symbol: str) -> AssetClass:
    """Classify a desk symbol for paper simulation routing."""
    raw = _norm(symbol)
    if not raw:
        return AssetClass("equity", "", "empty")
    # Option OCC-ish: AAPL240119C00150000 (root + YYMMDD + C/P + 8-digit strike)
    if len(raw) >= 15:
        right = raw[-9:-8]
        strike = raw[-8:]
        yymmdd = raw[-15:-9]
        if right in "CP" and strike.isdigit() and yymmdd.isdigit():
            root = raw[:-15]
            return AssetClass("option", root or raw, "OCC-style option · paper premium stub")
    if " " in raw and raw.split()[-1][:1] in "CP" and any(ch.isdigit() for ch in raw):
        root = raw.split()[0]
        return AssetClass("option", root, "spaced option · paper premium stub")
    fut = future_spec(raw)
    if fut:
        return AssetClass("future", fut["root"], str(fut.get("name") or "future"))
    etfs = {
        "SPY",
        "QQQ",
        "IWM",
        "DIA",
        "XLK",
        "XLF",
        "XLE",
        "XLV",
        "XLI",
        "XLY",
        "XLP",
        "XLU",
        "XLB",
        "XLRE",
        "SMH",
        "TQQQ",
        "SQQQ",
        "UVXY",
        "VIXY",
        "GLD",
        "SLV",
        "USO",
        "TLT",
        "HYG",
        "LQD",
    }
    if raw in etfs or raw.startswith("XL"):
        return AssetClass("etf", raw, "ETF · cash equity paper rules")
    return AssetClass("equity", raw, "equity · RTH paper rules")


def future_spec(symbol: str) -> dict[str, Any] | None:
    """Return PAPER future contract spec, or None."""
    raw = _norm(symbol)
    if not raw:
        return None
    # Accept /ES, ES, ESH5, /ESH5 → root /ES
    cand = raw if raw.startswith("/") else f"/{raw}"
    roots = sorted(FUTURE_SPECS.keys(), key=len, reverse=True)
    for root in roots:
        bare = root[1:]
        if cand == root or cand.startswith(root) or raw == bare or raw.startswith(bare):
            spec = dict(FUTURE_SPECS[root])
            spec["root"] = root
            spec["symbol"] = raw
            spec["paper_only"] = True
            spec["live_locked"] = True
            return spec
    return None


def session_ok(symbol: str, when: datetime | None = None) -> dict[str, Any]:
    """Rough session gate. Futures: Globex 24/5. Equities/ETF: RTH Denver. Fail soft with ok=False."""
    now = when or datetime.now(tz=DENVER)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc).astimezone(DENVER)
    else:
        now = now.astimezone(DENVER)
    kind = classify_symbol(symbol).kind
    wd = now.weekday()  # Mon=0
    hhmm = now.hour * 100 + now.minute
    if kind == "future":
        # Sun 17:00 CT ≈ 16:00 MT through Fri 16:00 CT — approximate with Denver.
        if wd == 5:  # Saturday
            return {"ok": False, "kind": kind, "detail": "Futures closed Saturday (paper Globex 24/5)"}
        if wd == 6 and hhmm < 1600:
            return {"ok": False, "kind": kind, "detail": "Futures pre-open Sunday (paper)"}
        if wd == 4 and hhmm >= 1500:
            return {"ok": False, "kind": kind, "detail": "Futures weekend break (paper approx)"}
        # Maintenance window note (does not hard-block every day in paper)
        maint = 1500 <= hhmm < 1600
        return {
            "ok": True,
            "kind": kind,
            "detail": "Globex paper session" + (" · maintenance window note" if maint else ""),
            "maintenance": maint,
        }
    # Equity / ETF / option — RTH 07:30–14:00 Denver (MST/MDT aligned to US equity)
    if wd >= 5:
        return {"ok": False, "kind": kind, "detail": "Weekend · RTH closed (paper)"}
    if hhmm < 730 or hhmm >= 1400:
        return {"ok": False, "kind": kind, "detail": "Outside RTH 07:30–14:00 Denver (paper)"}
    return {"ok": True, "kind": kind, "detail": "RTH paper session"}


def margin_check(symbol: str, contracts: float, equity: float) -> dict[str, Any]:
    """Simulated initial margin gate for futures paper. Equities always pass."""
    spec = future_spec(symbol)
    contracts = max(0.0, float(contracts or 0))
    equity = float(equity or 0)
    if not spec:
        return {
            "ok": True,
            "required": 0.0,
            "equity": equity,
            "detail": "No futures margin · equity/ETF/option cash rules",
            "live_locked": True,
        }
    required = float(spec["initial_margin"]) * contracts
    ok = equity + 1e-9 >= required and contracts > 0
    return {
        "ok": ok,
        "required": required,
        "equity": equity,
        "maint": float(spec["maint_margin"]) * contracts,
        "detail": (
            f"PAPER margin {required:,.0f} initial for {contracts:g} {spec['root']}"
            + ("" if ok else " · insufficient paper equity")
        ),
        "live_locked": True,
        "paper_only": True,
    }


def option_paper_premium(spot: float, strike: float, right: str = "C", days: float = 7.0) -> float:
    """Intrinsic + tiny time stub for paper options. Not Black–Scholes."""
    spot = float(spot or 0)
    strike = float(strike or 0)
    right = str(right or "C").upper()[:1]
    intrinsic = max(0.0, spot - strike) if right == "C" else max(0.0, strike - spot)
    time_value = max(0.05, 0.002 * spot * max(0.0, float(days)) / 30.0)
    return round(intrinsic + time_value, 4)


def simulate_fill(
    symbol: str,
    side: str,
    qty: float,
    price: float,
    *,
    sizing: str = "cash",
    equity: float = 0.0,
    risk_pct: float = 0.01,
    atr: float = 0.0,
    stop_atr_mult: float = 2.5,
    fee_bps: float = 0.0,
) -> dict[str, Any]:
    """Compute paper shares/contracts and notional. Never sends to a broker."""
    side = str(side or "buy").lower()
    price = float(price or 0)
    equity = float(equity or 0)
    fee = float(fee_bps or 0) / 10000.0
    kind = classify_symbol(symbol)
    sizing = str(sizing or "cash").lower()
    detail_parts: list[str] = [f"{kind.kind}", f"sizing={sizing}", "PAPER ONLY · LIVE LOCKED"]

    if price <= 0:
        return {
            "ok": False,
            "qty": 0.0,
            "notional": 0.0,
            "kind": kind.kind,
            "detail": "Bad price",
            "live_locked": True,
        }

    if kind.kind == "future":
        contracts = max(1.0, float(qty or 1)) if qty else 1.0
        if sizing in {"risk_pct", "risk_1pct", "risk_2pct", "atr", "atr_vol"}:
            spec = future_spec(symbol) or {}
            stop_pts = max(float(atr or 0) * float(stop_atr_mult or 2.5), float(spec.get("tick_size") or 0.25) * 4)
            risk_dollars = equity * (0.02 if "2" in sizing else float(risk_pct or 0.01))
            tick_val = float(spec.get("tick_value") or 1.0)
            tick = float(spec.get("tick_size") or 0.25)
            dollars_per_pt = tick_val / tick if tick else float(spec.get("point_mult") or 1)
            risk_per = stop_pts * dollars_per_pt
            contracts = max(1.0, min(20.0, risk_dollars / risk_per)) if risk_per > 0 else 1.0
            contracts = float(int(contracts))  # whole contracts
            detail_parts.append(f"risk→{contracts:g} ct")
        elif qty and float(qty) > 0:
            contracts = float(int(float(qty)))
        m = margin_check(symbol, contracts, equity)
        notional = contracts * price * float((future_spec(symbol) or {}).get("point_mult") or 1)
        return {
            "ok": bool(m["ok"]),
            "qty": contracts,
            "notional": notional,
            "kind": "future",
            "margin": m,
            "detail": " · ".join(detail_parts + [str(m.get("detail") or "")]),
            "live_locked": True,
            "paper_only": True,
        }

    # Equity / ETF / option premium units
    if side != "buy":
        q = max(0.0, float(qty or 0))
        return {
            "ok": q > 0,
            "qty": q,
            "notional": q * price,
            "kind": kind.kind,
            "detail": " · ".join(detail_parts + ["sell uses open qty"]),
            "live_locked": True,
        }

    pay = price * (1 + fee)
    max_notional_pct = 0.18
    # Cash all-in is banned — coerce legacy cash to atr_vol.
    if sizing in {"cash", "all_in", "all-in"}:
        sizing = "atr_vol"
        detail_parts.append("cash all-in banned→atr_vol")
    # Hard max base risk 1.0%.
    use_risk = min(0.01, max(0.0015, float(risk_pct or 0.01)))
    stop_mult = float(stop_atr_mult or 1.5)
    if sizing in {"risk_1pct", "risk_pct", "risk", "risk_2pct"}:
        stop = max(price * 0.01, float(atr or 0) * stop_mult)
        risk_dollars = equity * use_risk
        shares = risk_dollars / stop if stop > 0 else 0.0
        shares = min(shares, equity / pay) if pay > 0 else 0.0
        detail_parts.append(f"{use_risk*100:.2f}% equity risk (capped ≤1%)")
    elif sizing in {"atr", "atr_vol"}:
        stop = max(1e-9, float(atr or 0) * stop_mult if float(atr or 0) > 0 else price * 0.01)
        risk_dollars = equity * use_risk
        shares = risk_dollars / stop if stop > 0 else 0.0
        shares = min(shares, equity / pay) if pay > 0 else 0.0
        detail_parts.append(f"ATR×{stop_mult:g} stop")
    else:
        # Unknown mode → atr_vol fail-closed, never all-in.
        stop = max(1e-9, float(atr or 0) * stop_mult if float(atr or 0) > 0 else price * 0.01)
        shares = (equity * use_risk) / stop if stop > 0 else 0.0
        shares = min(shares, equity / pay) if pay > 0 else 0.0
        detail_parts.append("unknown sizing→atr_vol")

    # Prefer a pre-capped qty from shares_for_buy when present.
    if qty and float(qty) > 0:
        shares = min(shares, float(qty)) if shares > 0 else float(qty)

    # Hard notional cap — never cash all-in even on tiny ATR.
    if pay > 0 and equity > 0:
        shares = min(shares, (equity * max_notional_pct) / pay)

    shares = max(0.0, float(shares))
    return {
        "ok": shares > 0,
        "qty": shares,
        "notional": shares * price,
        "kind": kind.kind,
        "detail": " · ".join(detail_parts + [f"≤{int(max_notional_pct*100)}% notional"]),
        "live_locked": True,
        "paper_only": True,
        "cash_all_in": False,
        "max_notional_pct": max_notional_pct * 100,
    }


def asset_view(symbol: str, *, equity: float = 10000.0) -> dict[str, Any]:
    """Desk/API snapshot for one symbol."""
    cls = classify_symbol(symbol)
    sess = session_ok(symbol)
    fut = future_spec(symbol)
    margin = margin_check(symbol, 1.0, equity) if fut else None
    return {
        "symbol": _norm(symbol),
        "class": asdict(cls),
        "session": sess,
        "future": fut,
        "margin_1ct": margin,
        "live_locked": True,
        "paper_only": True,
        "phase": "C",
    }

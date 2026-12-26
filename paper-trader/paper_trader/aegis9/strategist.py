"""AEGIS-9 strategist — TradeDecision JSON only.

Deterministic gate evaluation matching the runtime prompt.
Does NOT call an LLM and does NOT invent quotes.
Paper only · Live locked · default action NO_TRADE.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any

from paper_trader.aegis9.telemetry_signals import GreenSignalMonitor, ctx_regime


STRATEGIST_SYSTEM_PROMPT = """You are AEGIS-9, an autonomous institutional Portfolio Manager & Chief Risk Officer. Default action is NO_TRADE.

EVALUATE ALL 5 GREEN SIGNAL GATES IN STRICT SEQUENCE:
- Gate 1 (Risk): Verify daily_pnl > -2.0%, weekly_pnl > -5.0%, consecutive_losses < 3.
- Gate 2 (Liquidity): Verify no macro event within T-45m/+15m, spread <= 2.0x baseline, RVOL >= 0.75.
- Gate 3 (Regime): Classify regime (EXPANSION_TREND, COMPRESSION_BREAKOUT, MEAN_REVERSION, TOXIC_CHOP). Abort in TOXIC_CHOP or when fighting 4H/1D structure without a liquidity sweep + Market Structure Shift.
- Gate 4 (Memory): Check `active_trade_lessons`. If a high-weight lesson flags this setup/session/funding profile as negative expectancy, abort.
- Gate 5 (Devil's Advocate): Construct the strongest counter-thesis (`primary_trap_risk`) and score `trap_probability` (0.00-1.00). Abort if `trap_probability > 0.35` or net R:R < 1:2.0.

OUTPUT ONLY VALID RAW JSON matching the `TradeDecision` Pydantic schema, including explicit boolean green_signals (`sig_1a_risk`, `sig_1b_liquidity`, `sig_1c_regime`, `sig_1d_memory`, `sig_1e_adversarial`) and `master_green_signal`. No prose outside JSON.

HARD CONSTRAINTS FOR THIS DESK:
- Paper only. Live locked. Never unlock Live. Never invent quotes, funding, OI, or macro calendars.
- Missing feeds → gate false (fail closed).
"""


@dataclass
class TradeDecision:
    action: str = "NO_TRADE"  # NO_TRADE | PAPER_BUY | PAPER_SELL
    asset: str | None = None
    regime: str | None = None
    primary_trap_risk: str | None = None
    trap_probability: float | None = None
    risk_reward: float | None = None
    sig_1a_risk: bool = False
    sig_1b_liquidity: bool = False
    sig_1c_regime: bool = False
    sig_1d_memory: bool = False
    sig_1e_adversarial: bool = False
    master_green_signal: bool = False
    paper_router_armed: bool = False
    live_locked: bool = True
    paper_only: bool = True
    not_a_forecast: bool = True
    veto_codes: list[str] = field(default_factory=list)
    detail: str = "Default NO_TRADE · Live locked"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _score_trap(market: dict[str, Any], elite: dict[str, Any]) -> tuple[str, float | None, float | None]:
    """Deterministic devil's-advocate scores from structure — never invent fills."""
    structure = str(market.get("htf_4h_structure") or "")
    rvol = market.get("rvol")
    sweep = (market.get("key_levels") or {}).get("recent_liquidity_sweep")
    bias = str((elite or {}).get("bias") or "FLAT")
    # Without explicit trap/RR inputs, leave null (fail closed for SIG-1E strict).
    trap = None
    rr = None
    thesis = "Insufficient closed-bar context for adversarial score"
    if structure and bias in {"LONG", "SHORT"}:
        thesis = (
            "Fade into HTF structure / stop-run against bias"
            if not sweep
            else "Failed sweep reclaim / liquidity void above entry"
        )
        # Soft heuristic only when RVOL known — still optional for caller override.
        try:
            rv = float(rvol) if rvol is not None else None
        except (TypeError, ValueError):
            rv = None
        if rv is not None:
            trap = 0.22 if rv >= 1.2 and sweep else 0.40 if rv < 0.75 else 0.30
            rr = 2.2 if sweep and rv >= 1.0 else 1.6
    return thesis, trap, rr


def evaluate_strategist(ctx: dict[str, Any] | None = None) -> dict[str, Any]:
    """Evaluate gates in strict sequence. Default NO_TRADE. Never routes Live."""
    ctx = dict(ctx or {})
    account = ctx.get("account_state") or {}
    market = ctx.get("market_data") or {}
    elite = ctx.get("elite") or {}

    # Allow caller to supply adversarial scores; otherwise compute optional heuristic.
    if ctx.get("trap_probability") is None or ctx.get("risk_reward") is None:
        thesis, trap, rr = _score_trap(market, elite)
        ctx.setdefault("trap_probability", trap)
        ctx.setdefault("risk_reward", rr)
    else:
        thesis = str(ctx.get("primary_trap_risk") or "Caller-supplied trap thesis")

    monitor = GreenSignalMonitor().evaluate(ctx)
    p1 = monitor.get("process_1_execution") or {}
    sig_1a = bool((p1.get("sig_1a_risk") or {}).get("ok"))
    sig_1b = bool((p1.get("sig_1b_liquidity") or {}).get("ok"))
    sig_1c = bool((p1.get("sig_1c_regime") or {}).get("ok"))
    sig_1d = bool((p1.get("sig_1d_memory") or {}).get("ok"))
    sig_1e = bool((p1.get("sig_1e_adversarial") or {}).get("ok"))
    master = p1.get("master_execution") or {}
    master_ok = bool(master.get("ok"))
    paper_armed = bool(master.get("paper_router_armed"))

    vetoes: list[str] = []
    for key in (
        "sig_1a_risk",
        "sig_1b_liquidity",
        "sig_1c_regime",
        "sig_1d_memory",
        "sig_1e_adversarial",
        "master_execution",
    ):
        row = p1.get(key) or {}
        if not row.get("ok"):
            vetoes.append(str(row.get("detail") or key))

    regime = ctx_regime(market, elite)
    action = "NO_TRADE"
    bias = str((elite or {}).get("bias") or "FLAT")
    if paper_armed and bias == "LONG":
        action = "PAPER_BUY"
    elif paper_armed and bias == "SHORT":
        # Spot paper desk has no native short — keep NO_TRADE with note.
        action = "NO_TRADE"
        vetoes.append("SPOT_PAPER_NO_NATIVE_SHORT")
    elif paper_armed and bias == "FLAT":
        action = "NO_TRADE"

    decision = TradeDecision(
        action=action if paper_armed and bias == "LONG" else "NO_TRADE",
        asset=str(market.get("asset") or ctx.get("symbol") or "") or None,
        regime=regime,
        primary_trap_risk=thesis,
        trap_probability=ctx.get("trap_probability"),
        risk_reward=ctx.get("risk_reward"),
        sig_1a_risk=sig_1a,
        sig_1b_liquidity=sig_1b,
        sig_1c_regime=sig_1c,
        sig_1d_memory=sig_1d,
        sig_1e_adversarial=sig_1e,
        master_green_signal=master_ok,
        paper_router_armed=paper_armed,
        veto_codes=vetoes,
        detail=(
            "MASTER EXECUTION GREEN · paper router"
            if master_ok
            else (
                "PAPER ROUTER ARMED · Live locked · Not a forecast"
                if paper_armed
                else "NO_TRADE · " + (vetoes[0] if vetoes else "gates red")
            )
        ),
    )
    out = decision.to_dict()
    out["aegis9"] = {
        "master_badge": monitor.get("master_badge"),
        "state": monitor.get("state"),
        "process_1": p1,
        "system_prompt_embedded": True,
        "live_routing": False,
    }
    out["system_prompt"] = STRATEGIST_SYSTEM_PROMPT
    return out

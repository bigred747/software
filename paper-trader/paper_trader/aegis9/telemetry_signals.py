"""AEGIS-9 GreenSignalMonitor — 5-stage GREEN / RED telemetry.

Paper only · Live locked · fail closed · never invents quotes or macro calendars.
SIG-4 / SIG-5 always RED VETO with LIVE_LOCKED — this desk never auto-promotes to Live.
"""

from __future__ import annotations

from typing import Any

from paper_trader.aegis9.graduation import graduation_progress_view


GREEN = "🟢"
RED = "🔴"


def _num(v: Any) -> float | None:
    try:
        n = float(v)
    except (TypeError, ValueError):
        return None
    return n if n == n else None  # noqa: PLR0124 — NaN check


def _signal(code: str, ok: bool, detail: str, *, degraded: bool = False) -> dict[str, Any]:
    return {
        "code": code,
        "ok": bool(ok),
        "badge": GREEN if ok else RED,
        "status": "GREEN" if ok else "RED",
        "degraded": bool(degraded),
        "detail": detail,
    }


class GreenSignalMonitor:
    """Evaluates AEGIS-9 processes 1–5 from desk context. Never unlocks Live."""

    VERSION = "AEGIS-9 V5.0"
    LIVE_LOCKED = True

    def evaluate(self, ctx: dict[str, Any] | None = None) -> dict[str, Any]:
        ctx = ctx or {}
        account = ctx.get("account_state") or {}
        market = ctx.get("market_data") or {}
        elite = ctx.get("elite") or {}
        lessons = ctx.get("trade_lessons") or ctx.get("active_trade_lessons") or []
        folder = ctx.get("folder")
        trades = ctx.get("trades")
        kill_switch = bool(ctx.get("kill_switch") or ctx.get("KILL_SWITCH"))
        paper_on = ctx.get("paper_on", True) is not False
        # Desk invariant: Live is always locked. Ignore client unlock attempts.
        live_locked = True

        process_1 = self._process_1_execution(
            account=account,
            market=market,
            elite=elite,
            lessons=lessons,
            kill_switch=kill_switch,
            paper_on=paper_on,
            live_locked=live_locked,
            trap_probability=_num(ctx.get("trap_probability")),
            risk_reward=_num(ctx.get("risk_reward")),
        )
        progress = graduation_progress_view(folder=folder, trades=trades)
        process_2 = self._process_2_paper_learning(progress)
        process_3 = self._process_3_memory(ctx.get("autopsy") or {}, lessons)
        process_4 = self._process_4_canary(progress)
        process_5 = self._process_5_production(progress, ctx.get("live_equity_curve"))

        master = process_1.get("master_execution") or {}
        return {
            "version": self.VERSION,
            "paper_only": True,
            "live_locked": True,
            "not_a_forecast": True,
            "kill_switch": kill_switch,
            "graduation_progress": progress,
            "process_1_execution": process_1,
            "process_2_paper_learning": process_2,
            "process_3_self_learning": process_3,
            "process_4_live_canary": process_4,
            "process_5_live_production": process_5,
            "master_execution_green": bool(master.get("ok")),
            "master_badge": master.get("badge") or RED,
            "state": "STATE_0_PAPER",
            "detail": (
                "AEGIS-9 · paper desk · Live Canary/Production permanently RED (LIVE_LOCKED). "
                "Not a forecast."
            ),
        }

    def _process_1_execution(
        self,
        *,
        account: dict[str, Any],
        market: dict[str, Any],
        elite: dict[str, Any],
        lessons: list[Any],
        kill_switch: bool,
        paper_on: bool,
        live_locked: bool,
        trap_probability: float | None,
        risk_reward: float | None,
    ) -> dict[str, Any]:
        daily = _num(account.get("daily_pnl_pct"))
        weekly = _num(account.get("weekly_pnl_pct"))
        losses = int(account.get("consecutive_losses") or 0)
        # SIG-1A Risk
        risk_ok = (
            paper_on
            and live_locked
            and not kill_switch
            and (daily is None or daily > -2.0)
            and (weekly is None or weekly > -5.0)
            and losses < 3
        )
        risk_bits = []
        if not paper_on:
            risk_bits.append("PAPER_OFF")
        if not live_locked:
            risk_bits.append("LIVE_UNLOCK_REFUSED")
        if kill_switch:
            risk_bits.append("KILL_SWITCH")
        if daily is not None and daily <= -2.0:
            risk_bits.append(f"DAILY_PNL_{daily}")
        if weekly is not None and weekly <= -5.0:
            risk_bits.append(f"WEEKLY_PNL_{weekly}")
        if losses >= 3:
            risk_bits.append(f"CONSEC_LOSSES_{losses}")
        if daily is None:
            risk_bits.append("DAILY_PNL_UNREAD")
        sig_1a = _signal(
            "SIG-1A",
            risk_ok and daily is not None,
            (
                "RISK & DRAWDOWN GREEN"
                if risk_ok and daily is not None
                else "RED VETO · " + (", ".join(risk_bits) or "RISK_UNREAD")
            ),
        )

        # SIG-1B Liquidity & Macro — never invent macro NONE
        rvol = _num(market.get("rvol"))
        spread = _num(market.get("spread_bps"))
        baseline = _num(market.get("baseline_spread_bps"))
        macro = market.get("upcoming_macro_events_60m")
        spread_ok = (
            spread is not None
            and baseline is not None
            and baseline > 0
            and spread <= 2.0 * baseline
        )
        rvol_ok = rvol is not None and rvol >= 0.75
        macro_known = macro is not None and str(macro).upper() != "NULL"
        macro_clear = macro_known and str(macro).upper() in {"NONE", "CLEAR", ""}
        # Without macro/spread feeds: fail closed for strict live; paper path can be degraded GREEN on RVOL only.
        liq_strict = spread_ok and rvol_ok and macro_clear
        liq_paper = rvol_ok and not macro_known  # degraded paper — macro No feed
        sig_1b_ok = liq_strict or liq_paper
        sig_1b = _signal(
            "SIG-1B",
            sig_1b_ok,
            (
                "LIQUIDITY & MACRO GREEN"
                if liq_strict
                else (
                    "LIQUIDITY GREEN (PAPER DEGRADED · macro/spread No feed)"
                    if liq_paper
                    else "RED VETO · "
                    + (
                        "MACRO_NO_FEED"
                        if not macro_known
                        else "MACRO_WINDOW"
                        if not macro_clear
                        else ""
                    )
                    + (
                        " · SPREAD_NO_FEED"
                        if spread is None
                        else ("" if spread_ok else " · SPREAD_WIDE")
                    )
                    + ("" if rvol_ok else " · RVOL_LOW_OR_UNREAD")
                )
            ),
            degraded=bool(liq_paper and not liq_strict),
        )

        # SIG-1C Regime & HTF
        structure = str(market.get("htf_4h_structure") or "")
        regime = str(ctx_regime(market, elite))
        toxic = regime == "TOXIC_CHOP" or structure in {"RANGE_UNCLEAR", "CONTRACTING_RANGE"} and (
            _num((elite or {}).get("entropy")) or 0
        ) > 0.88
        sweep = (market.get("key_levels") or {}).get("recent_liquidity_sweep")
        bias = str((elite or {}).get("bias") or "FLAT")
        align = bias in {"LONG", "SHORT"} or bool(sweep)
        regime_ok = not toxic and (align or structure in {"BULLISH_HIGHER_HIGHS", "BEARISH_LOWER_LOWS"})
        # Entropy chop from elite
        if (elite or {}).get("allowed") is False and "CHOP" in str((elite or {}).get("detail") or ""):
            regime_ok = False
            toxic = True
        sig_1c = _signal(
            "SIG-1C",
            regime_ok and structure != "",
            (
                f"REGIME & HTF GREEN · {regime or structure}"
                if regime_ok and structure
                else "RED VETO · TOXIC_CHOP"
                if toxic
                else "RED VETO · HTF_MISALIGN_OR_UNREAD"
            ),
        )

        # SIG-1D Memory & Edge
        blocking = [
            L
            for L in lessons
            if isinstance(L, dict)
            and float(L.get("confidence_weight") or 0) >= 1.2
            and L.get("blocks_setup")
        ]
        mem_ok = len(blocking) == 0
        sig_1d = _signal(
            "SIG-1D",
            mem_ok,
            (
                "MEMORY & EDGE GREEN · no high-weight warning"
                if mem_ok
                else f"RED VETO · LESSON_BLOCK · {len(blocking)} active"
            ),
        )

        # SIG-1E Adversarial
        trap = trap_probability if trap_probability is not None else _num((elite or {}).get("trap_probability"))
        rr = risk_reward if risk_reward is not None else _num((elite or {}).get("risk_reward"))
        # Fail closed: missing trap/RR → RED (never invent 0.0 / 2.0)
        adv_ok = trap is not None and rr is not None and trap <= 0.35 and rr >= 2.0
        sig_1e = _signal(
            "SIG-1E",
            adv_ok,
            (
                f"ADVERSARIAL CRITIQUE GREEN · trap {trap} · R:R {rr}"
                if adv_ok
                else "RED VETO · "
                + (
                    "TRAP_RR_UNREAD"
                    if trap is None or rr is None
                    else f"TRAP_{trap}_OR_RR_{rr}"
                )
            ),
        )

        all_green = all(s["ok"] for s in (sig_1a, sig_1b, sig_1c, sig_1d, sig_1e))
        # Paper router: allow when risk+regime+memory green and 1B paper-degraded; 1E may soft-pass for paper with elite allowed
        paper_router = (
            sig_1a["ok"]
            and sig_1b["ok"]
            and sig_1c["ok"]
            and sig_1d["ok"]
            and (sig_1e["ok"] or bool((elite or {}).get("allowed")))
        )
        master = _signal(
            "EXECUTION",
            all_green,
            (
                "EXECUTION GREEN -> ROUTING ORDER"
                if all_green
                else (
                    "PAPER ROUTER ARMED (degraded / elite) · Live locked"
                    if paper_router
                    else "RED VETO · MASTER_EXECUTION_BLOCKED"
                )
            ),
            degraded=bool(paper_router and not all_green),
        )
        # Expose paper_router separately — never claims Live execution green.
        master["paper_router_armed"] = paper_router
        master["live_routing"] = False

        return {
            "sig_1a_risk": sig_1a,
            "sig_1b_liquidity": sig_1b,
            "sig_1c_regime": sig_1c,
            "sig_1d_memory": sig_1d,
            "sig_1e_adversarial": sig_1e,
            "master_execution": master,
            "signals": [sig_1a, sig_1b, sig_1c, sig_1d, sig_1e, master],
        }

    def _process_2_paper_learning(self, progress: dict[str, Any]) -> dict[str, Any]:
        trades = int(progress.get("paper_trades") or 0)
        regimes = int(progress.get("distinct_regimes_traded") or 0)
        pf = _num(progress.get("profit_factor"))
        sharpe = _num(progress.get("sharpe_ratio"))
        dd = _num(progress.get("paper_max_drawdown"))
        wr = _num(progress.get("win_rate"))

        sig_2a = _signal(
            "SIG-2A",
            trades >= 100 and regimes >= 2,
            (
                f"SAMPLE & REGIME GREEN · {trades} trades · {regimes} regimes"
                if trades >= 100 and regimes >= 2
                else f"RED VETO · SAMPLE · trades {trades}/100 · regimes {regimes}/2"
            ),
        )
        sig_2b = _signal(
            "SIG-2B",
            pf is not None and sharpe is not None and pf >= 1.45 and sharpe >= 1.50,
            (
                f"EXPECTANCY GREEN · PF {pf} · Sharpe {sharpe}"
                if pf is not None and sharpe is not None and pf >= 1.45 and sharpe >= 1.50
                else f"RED VETO · EXPECTANCY · PF {pf} · Sharpe {sharpe}"
            ),
        )
        sig_2c = _signal(
            "SIG-2C",
            dd is not None and wr is not None and dd < 6.0 and wr >= 42.0,
            (
                f"CAPITAL DISCIPLINE GREEN · DD {dd}% · WR {wr}%"
                if dd is not None and wr is not None and dd < 6.0 and wr >= 42.0
                else f"RED VETO · DISCIPLINE · DD {dd} · WR {wr}"
            ),
        )
        # SIG-2D: Live API / websocket — this desk has no Live unlock. Always RED.
        sig_2d = _signal(
            "SIG-2D",
            False,
            "RED VETO · LIVE_API_LOCKED · paper only · withdraw/trade Live never enabled",
        )
        return {
            "sig_2a_sample": sig_2a,
            "sig_2b_expectancy": sig_2b,
            "sig_2c_discipline": sig_2c,
            "sig_2d_infrastructure": sig_2d,
            "all_green": False,  # 2D permanently blocks Live graduation
            "paper_milestones_green": all(s["ok"] for s in (sig_2a, sig_2b, sig_2c)),
            "signals": [sig_2a, sig_2b, sig_2c, sig_2d],
        }

    def _process_3_memory(self, autopsy: dict[str, Any], lessons: list[Any]) -> dict[str, Any]:
        has_autopsy = bool(
            autopsy.get("mae") is not None
            or autopsy.get("mfe") is not None
            or autopsy.get("classification")
        )
        sig_3a = _signal(
            "SIG-3A",
            has_autopsy,
            (
                f"AUTOPSY GREEN · {autopsy.get('classification') or 'logged'}"
                if has_autopsy
                else "RED VETO · AUTOPSY_PENDING · close a paper trade"
            ),
        )
        distilled = [
            L
            for L in lessons
            if isinstance(L, dict) and float(L.get("confidence_weight") or 0) >= 1.0
        ]
        sig_3b = _signal(
            "SIG-3B",
            len(distilled) > 0,
            (
                f"LESSON DISTILLATION GREEN · {len(distilled)} rules"
                if distilled
                else "RED VETO · NO_LESSON_YET"
            ),
        )
        pruned = bool(autopsy.get("pruned") or autopsy.get("memory_pruned"))
        top = [
            L
            for L in lessons
            if isinstance(L, dict) and float(L.get("confidence_weight") or 0) >= 1.2
        ][:5]
        sig_3c = _signal(
            "SIG-3C",
            pruned or len(top) > 0 or len(lessons) == 0,
            (
                f"MEMORY PRUNING GREEN · top {len(top)} promoted"
                if top or pruned
                else "MEMORY PRUNING GREEN · empty lesson book"
                if not lessons
                else "RED VETO · PRUNE_PENDING"
            ),
        )
        return {
            "sig_3a_autopsy": sig_3a,
            "sig_3b_distillation": sig_3b,
            "sig_3c_pruning": sig_3c,
            "signals": [sig_3a, sig_3b, sig_3c],
        }

    def _process_4_canary(self, progress: dict[str, Any]) -> dict[str, Any]:
        # Permanently locked — never auto-promote.
        veto = "RED VETO · LIVE_LOCKED · Canary refused on paper desk"
        sig_4a = _signal("SIG-4A", False, veto)
        sig_4b = _signal("SIG-4B", False, veto)
        sig_4c = _signal("SIG-4C", False, veto)
        return {
            "sig_4a_volume": sig_4a,
            "sig_4b_slippage": sig_4b,
            "sig_4c_live_edge": sig_4c,
            "state": "STATE_0_PAPER",
            "auto_promote": False,
            "signals": [sig_4a, sig_4b, sig_4c],
            "detail": veto,
        }

    def _process_5_production(
        self, progress: dict[str, Any], live_curve: Any
    ) -> dict[str, Any]:
        veto = "RED VETO · LIVE_LOCKED · Production refused · AUTO-DEMOTE N/A (never left paper)"
        sig_5a = _signal("SIG-5A", False, veto)
        shield = _signal(
            "AUTO-DEMOTE-SHIELD",
            True,  # shield armed (protective) — Live never engaged
            "🟢 SHIELD ARMED · Live locked · quarantine default · paper only",
        )
        shield["badge"] = GREEN
        shield["status"] = "GREEN"
        return {
            "sig_5a_health": sig_5a,
            "auto_demote_shield": shield,
            "state": "STATE_0_PAPER",
            "auto_promote": False,
            "signals": [sig_5a, shield],
            "detail": veto,
        }


def ctx_regime(market: dict[str, Any], elite: dict[str, Any]) -> str:
    structure = str(market.get("htf_4h_structure") or "")
    entropy = _num((elite or {}).get("entropy"))
    if entropy is not None and entropy > 0.88:
        return "TOXIC_CHOP"
    if structure == "BULLISH_HIGHER_HIGHS":
        return "EXPANSION_TREND"
    if structure == "BEARISH_LOWER_LOWS":
        return "EXPANSION_TREND"
    if structure == "CONTRACTING_RANGE":
        return "COMPRESSION_BREAKOUT"
    if structure == "EXPANDING_RANGE":
        return "MEAN_REVERSION"
    return "TOXIC_CHOP" if not structure else "MEAN_REVERSION"


def evaluate_aegis9(ctx: dict[str, Any] | None = None) -> dict[str, Any]:
    return GreenSignalMonitor().evaluate(ctx)

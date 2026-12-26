"""AEGIS-9 V5.0 — Green Signal telemetry for Paper Trader.

Paper only · Live locked · fail closed · never invents quotes.
Live Canary / Production stages always emit RED VETO (LIVE_LOCKED).
"""

from paper_trader.aegis9.telemetry_signals import GreenSignalMonitor, evaluate_aegis9
from paper_trader.aegis9.strategist import TradeDecision, evaluate_strategist

__all__ = [
    "GreenSignalMonitor",
    "evaluate_aegis9",
    "TradeDecision",
    "evaluate_strategist",
]

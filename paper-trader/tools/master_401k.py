"""Alias module: tools.master_401k → evaluate_master_401k (2.1.4 Tools registry)."""

try:
    from tools.master_401k_planner import TOOL_ID, TOOL_LABEL, evaluate_master_401k
except ImportError:
    from master_401k_planner import TOOL_ID, TOOL_LABEL, evaluate_master_401k  # type: ignore

__all__ = ["evaluate_master_401k", "TOOL_ID", "TOOL_LABEL"]

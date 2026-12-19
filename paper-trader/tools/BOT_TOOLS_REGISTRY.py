"""Registry of finance planning tools shipped with the Paper Trader desk.

Importable by CLI, doctor, and future agent routers. Adding a tool here is the
manifest contract — keep ``id`` stable.
"""

from __future__ import annotations

from typing import Any, Callable

try:
    from tools.master_401k_planner import (  # type: ignore
        TOOL_LABEL as F401K_LABEL,
        evaluate_master_401k,
    )
    from tools.master_option_finder import (  # type: ignore
        TOOL_ID as OPT_ID,
        TOOL_LABEL as OPT_LABEL,
        find_optimal_option_strike,
    )
    from tools.options_scanner import (  # type: ignore
        TOOL_ID as SCAN_ID,
        TOOL_LABEL as SCAN_LABEL,
        scan_options,
    )
    from tools.k401_scanner import (  # type: ignore
        TOOL_ID as K401_ID,
        TOOL_LABEL as K401_LABEL,
        scan_k401,
    )
except ImportError:  # running as package sibling
    from master_401k_planner import (  # type: ignore
        TOOL_LABEL as F401K_LABEL,
        evaluate_master_401k,
    )
    from master_option_finder import (  # type: ignore
        TOOL_ID as OPT_ID,
        TOOL_LABEL as OPT_LABEL,
        find_optimal_option_strike,
    )
    from options_scanner import (  # type: ignore
        TOOL_ID as SCAN_ID,
        TOOL_LABEL as SCAN_LABEL,
        scan_options,
    )
    from k401_scanner import (  # type: ignore
        TOOL_ID as K401_ID,
        TOOL_LABEL as K401_LABEL,
        scan_k401,
    )

ToolFn = Callable[..., dict[str, Any]]

BOT_TOOLS: list[dict[str, Any]] = [
    {
        "id": "master_401k",
        "label": F401K_LABEL,
        "module": "tools.master_401k",
        "entrypoint": "evaluate_master_401k",
        "cli": "master-401k",
        "dock": "f401k",
        "call": evaluate_master_401k,
        "summary": "IRS 2026/2027 limits, SECURE 2.0 Roth catch-up, pacing, 6 GREEN/RED signals",
    },
    {
        "id": OPT_ID,
        "label": OPT_LABEL,
        "module": "tools.master_option_finder",
        "entrypoint": "find_optimal_option_strike",
        "cli": "option-finder",
        "dock": "optionsdesk",
        "call": find_optimal_option_strike,
        "summary": "Product-class strike algorithms + GREEN/RED ladder (liquidity/Δ/earnings/ex-div/size)",
    },
    {
        "id": SCAN_ID,
        "label": SCAN_LABEL,
        "module": "tools.options_scanner",
        "entrypoint": "scan_options",
        "cli": "options-scanner",
        "dock": "optionsdesk",
        "call": scan_options,
        "summary": "Live multi-ticker options scanner ranked by EV / POP / Ann ROC / IVR / liquidity",
    },
    {
        "id": K401_ID,
        "label": K401_LABEL,
        "module": "tools.k401_scanner",
        "entrypoint": "scan_k401",
        "cli": "k401-scanner",
        "dock": "f401k",
        "call": scan_k401,
        "summary": "Fund fee-drag, drift, match capture & compliance scanner with GREEN/RED signals",
    },
]


def list_tools() -> list[dict[str, Any]]:
    return [
        {k: v for k, v in row.items() if k != "call"}
        for row in BOT_TOOLS
    ]


def get_tool(tool_id: str) -> dict[str, Any] | None:
    key = str(tool_id or "").strip().lower().replace("_", "-")
    for row in BOT_TOOLS:
        rid = str(row["id"]).lower().replace("_", "-")
        cli = str(row["cli"]).lower()
        if rid == key or cli == key or str(row["id"]).lower() == str(tool_id or "").strip().lower():
            return row
    # legacy aliases
    aliases = {
        "master-401k-planner": "master-401k",
        "master_401k_planner": "master_401k",
    }
    alt = aliases.get(str(tool_id or "").strip().lower()) or aliases.get(key)
    if alt:
        return get_tool(alt)
    return None


def run_tool(tool_id: str, **kwargs: Any) -> dict[str, Any]:
    row = get_tool(tool_id)
    if not row:
        raise KeyError(f"Unknown tool: {tool_id}")
    fn: ToolFn = row["call"]
    return fn(**kwargs)

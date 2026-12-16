"""Registry of finance planning tools shipped with the Paper Trader desk.

Importable by CLI, doctor, and future agent routers. Adding a tool here is the
manifest contract — keep ``id`` stable.
"""

from __future__ import annotations

from typing import Any, Callable

try:
    from tools.master_401k_planner import (  # type: ignore
        TOOL_ID as F401K_ID,
        TOOL_LABEL as F401K_LABEL,
        evaluate_master_401k,
    )
    from tools.master_option_finder import (  # type: ignore
        TOOL_ID as OPT_ID,
        TOOL_LABEL as OPT_LABEL,
        find_optimal_option_strike,
    )
except ImportError:  # running as package sibling
    from master_401k_planner import (  # type: ignore
        TOOL_ID as F401K_ID,
        TOOL_LABEL as F401K_LABEL,
        evaluate_master_401k,
    )
    from master_option_finder import (  # type: ignore
        TOOL_ID as OPT_ID,
        TOOL_LABEL as OPT_LABEL,
        find_optimal_option_strike,
    )

ToolFn = Callable[..., dict[str, Any]]

BOT_TOOLS: list[dict[str, Any]] = [
    {
        "id": F401K_ID,
        "label": F401K_LABEL,
        "module": "tools.master_401k_planner",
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
        "summary": "Expected-move strike selector + GREEN/RED ladder (liquidity/Δ/earnings/size)",
    },
]


def list_tools() -> list[dict[str, Any]]:
    return [
        {k: v for k, v in row.items() if k != "call"}
        for row in BOT_TOOLS
    ]


def get_tool(tool_id: str) -> dict[str, Any] | None:
    key = str(tool_id or "").strip().lower()
    for row in BOT_TOOLS:
        if row["id"] == key or row["cli"] == key:
            return row
    return None


def run_tool(tool_id: str, **kwargs: Any) -> dict[str, Any]:
    row = get_tool(tool_id)
    if not row:
        raise KeyError(f"Unknown tool: {tool_id}")
    fn: ToolFn = row["call"]
    return fn(**kwargs)

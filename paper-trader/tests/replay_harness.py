"""Deterministic replay entrypoint (Suites A–F).

Implementation lives in ``paper_trader.replay_harness``; this module is the
test-path blueprint named in the Phase-5 build order.
"""

from __future__ import annotations

from paper_trader.replay_harness import run_all_suites

if __name__ == "__main__":
    print(run_all_suites())

import json
import time
import numpy as np
import pandas as pd
import pytest

from backend.ai_desk_engine import MultiAssetAIDeskEngine


def _make_synthetic_bars(n: int = 160, seed: int = 42, trend: float = 0.001) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    dates = pd.date_range("2025-01-01", periods=n, freq="D", tz="UTC")
    rets = rng.normal(loc=trend, scale=0.02, size=n)
    close = 100.0 * np.exp(np.cumsum(rets))
    high = close * (1.0 + rng.uniform(0.002, 0.02, size=n))
    low = close * (1.0 - rng.uniform(0.002, 0.02, size=n))
    open_ = close * (1.0 + rng.normal(0, 0.005, size=n))
    volume = rng.uniform(100_000, 1_000_000, size=n)
    return pd.DataFrame(
        {"open": open_, "high": high, "low": low, "close": close, "volume": volume},
        index=dates,
    )


def test_fail_closed_on_missing_or_short_bars(tmp_path):
    """Invariant 2: Engine must return UNREAD and never invent missing feeds."""
    engine = MultiAssetAIDeskEngine(model_dir=str(tmp_path))

    # Case 1: Fewer than 80 closed bars
    short_df = _make_synthetic_bars(n=50)
    res_short = engine.evaluate_symbol("ES", "futures", short_df, is_closed_bar=True)
    assert res_short.status == "UNREAD"
    assert res_short.hmm_regime == "UNREAD"
    assert res_short.gbm_win_prob is None
    assert res_short.meta_pass is False
    assert res_short.ppo_size_multiplier == 0.0

    # Case 2: Missing/zero volume on latest bar
    zero_vol_df = _make_synthetic_bars(n=120)
    zero_vol_df.iloc[-1, zero_vol_df.columns.get_loc("volume")] = 0.0
    res_novol = engine.evaluate_symbol("XRP-USD", "crypto", zero_vol_df, is_closed_bar=True)
    assert res_novol.status == "UNREAD"
    assert res_novol.ppo_size_multiplier == 0.0


def test_forming_bar_never_locks_signal(tmp_path):
    """Invariant 1: Forming bars must remain FORMING_PREVIEW and never lock."""
    engine = MultiAssetAIDeskEngine(model_dir=str(tmp_path))
    df = _make_synthetic_bars(n=160, trend=0.003)
    engine.fit_walk_forward(df)

    res = engine.evaluate_symbol("SPY", "etf", df, is_closed_bar=False)
    assert res.is_closed_bar is False
    assert res.status == "FORMING_PREVIEW"
    assert any("NOT locked" in line for line in res.rationale)


def test_circuit_breaker_forces_zero_allocation(tmp_path):
    """Invariant 3: Tripped Denver-day breaker or Kill switch must force 0.0x sizing."""
    engine = MultiAssetAIDeskEngine(model_dir=str(tmp_path))
    df = _make_synthetic_bars(n=160, trend=0.004)
    engine.fit_walk_forward(df)

    res = engine.evaluate_symbol(
        "QQQ", "etf", df, is_closed_bar=True, breaker_tripped=True
    )
    assert res.ppo_size_multiplier == 0.0


def test_bear_liquidation_blocks_long_meta_gate(tmp_path):
    """Invariant 3: Sustained downtrend must classify as BEAR_LIQUIDATION and block longs."""
    engine = MultiAssetAIDeskEngine(model_dir=str(tmp_path))
    # Build mixed history followed by a steep bear leg
    bull_part = _make_synthetic_bars(n=120, seed=10, trend=0.003)
    bear_part = _make_synthetic_bars(n=60, seed=99, trend=-0.015)
    bear_part.index = pd.date_range(
        bull_part.index[-1] + pd.Timedelta(days=1), periods=60, freq="D", tz="UTC"
    )
    # Stitch price continuity
    scale = bull_part["close"].iloc[-1] / bear_part["open"].iloc[0]
    for col in ["open", "high", "low", "close"]:
        bear_part[col] = bear_part[col] * scale

    combined = pd.concat([bull_part, bear_part])
    engine.fit_walk_forward(combined)
    res = engine.evaluate_symbol("XRP-USD", "crypto", combined, is_closed_bar=True)

    assert res.hmm_regime == "BEAR_LIQUIDATION"
    assert res.meta_pass is False
    assert res.ppo_size_multiplier == 0.0


def test_inference_latency_budget_under_50ms(tmp_path):
    """First-Principles Performance: Single-symbol inference must execute in < 50ms."""
    engine = MultiAssetAIDeskEngine(model_dir=str(tmp_path))
    df = _make_synthetic_bars(n=180, trend=0.002)
    engine.fit_walk_forward(df)

    # Warm-up pass
    engine.evaluate_symbol("ES", "futures", df, is_closed_bar=True)

    t0 = time.perf_counter()
    res = engine.evaluate_symbol("ES", "futures", df, is_closed_bar=True)
    elapsed_ms = (time.perf_counter() - t0) * 1000.0

    assert res.status == "LOCKED"
    assert elapsed_ms < 50.0, f"Inference took {elapsed_ms:.2f}ms (budget: 50ms)"

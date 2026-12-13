"""Champion vs challenger monthly learning pipeline.

- Trains only on real data: daily bars the desk stored from the quote feed and fills in the
  hash-verified event log. Nothing synthetic is generated. Below the minimum sample size the
  champion stays on safe rule-based settings.
- Features are point-in-time; scalers and encoders are fitted on training folds only; folds are
  walk-forward with purge and embargo (see ``training`` and ``validation``).
- Promotion scores champion and challenger on the same out-of-sample folds by Calmar and max
  drawdown. The champion is re-scored every run; no baseline is seeded.
- Models are JSON signed with a keyed HMAC. Pickle is never read.
"""

from __future__ import annotations

import logging
import os
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping

from paper_trader.clock import utc_iso
from paper_trader.ml_pipeline import store
from paper_trader.ml_pipeline.drift import FeatureReference
from paper_trader.ml_pipeline.features import FEATURE_NAMES, snapshot
from paper_trader.ml_pipeline.history import QuoteHistory, RoundTrip, read_fill_events, round_trips
from paper_trader.ml_pipeline.signal_model import SignalModel
from paper_trader.ml_pipeline.store import ModelIntegrityError
from paper_trader.ml_pipeline.training import (
    MIN_ROWS,
    MIN_TRADES,
    Config,
    build_dataset,
    final_fit,
    make_folds,
    walk_forward,
)
from paper_trader.regime import DEFAULT_THRESHOLDS
from paper_trader.replay_harness import (
    ReplayHarness,
    suite_a_idempotency_ghost_fill,
    suite_b_flash_crash,
    suite_c_crash_recovery,
    suite_d_next_open_and_bar_burn,
    suite_e_session_boundaries,
    suite_f_walk_forward_economic,
)

log = logging.getLogger("paper_trader.ml.pipeline")

LOCK_NAME = "ml_monthly.lock"
CHAMPION_FILE = "champion.json"
LEGACY_CHAMPION = "champion.pkl"
MAX_SLIP_CAP = 50.0
DEFAULT_RISK = {"vol_spike": 2.0, "max_slip_bps": MAX_SLIP_CAP}
SPIKE_RANGE = (1.5, 3.0)
BROKER_PRIOR_WEIGHT = 20.0


@dataclass
class SlippageModel:
    mean_slip_bps: float = 5.0
    std_slip_bps: float = 2.0
    n: int = 0
    updated_at: str = ""
    simulated_fills: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "mean_slip_bps": self.mean_slip_bps,
            "std_slip_bps": self.std_slip_bps,
            "n": self.n,
            "updated_at": self.updated_at,
            "simulated_fills": self.simulated_fills,
        }

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any] | None) -> "SlippageModel":
        raw = raw or {}
        return cls(
            float(raw.get("mean_slip_bps", 5.0)),
            float(raw.get("std_slip_bps", 2.0)),
            int(raw.get("n", 0)),
            str(raw.get("updated_at", "")),
            int(raw.get("simulated_fills", 0)),
        )


@dataclass
class ChampionBundle:
    version: str
    created_at: str
    regime_thresholds: dict[str, float]
    slippage: SlippageModel
    risk: dict[str, float] = field(default_factory=lambda: dict(DEFAULT_RISK))
    entry_probability: float | None = None
    signal: dict[str, Any] | None = None
    drift_reference: dict[str, Any] | None = None
    source: str = "rule_based"
    data: dict[str, Any] = field(default_factory=dict)
    metrics: dict[str, float] = field(default_factory=dict)
    signature: str = ""

    def to_payload(self) -> dict[str, Any]:
        return {
            "version": self.version,
            "created_at": self.created_at,
            "regime_thresholds": dict(self.regime_thresholds),
            "slippage": self.slippage.to_dict(),
            "risk": dict(self.risk),
            "entry_probability": self.entry_probability,
            "signal": self.signal,
            "drift_reference": self.drift_reference,
            "source": self.source,
            "data": self.data,
            "metrics": dict(self.metrics),
        }

    def to_dict(self) -> dict[str, Any]:
        return {**self.to_payload(), "signature": self.signature}

    @classmethod
    def from_payload(cls, payload: Mapping[str, Any], signature: str = "") -> "ChampionBundle":
        entry = payload.get("entry_probability")
        return cls(
            version=str(payload.get("version") or "v0"),
            created_at=str(payload.get("created_at") or ""),
            regime_thresholds={str(k): float(v) for k, v in dict(payload.get("regime_thresholds") or {}).items()},
            slippage=SlippageModel.from_dict(payload.get("slippage")),
            risk={str(k): float(v) for k, v in dict(payload.get("risk") or DEFAULT_RISK).items()},
            entry_probability=None if entry is None else float(entry),
            signal=payload.get("signal"),
            drift_reference=payload.get("drift_reference"),
            source=str(payload.get("source") or "rule_based"),
            data=dict(payload.get("data") or {}),
            metrics={str(k): float(v) for k, v in dict(payload.get("metrics") or {}).items()},
            signature=signature,
        )

    def config(self) -> Config:
        return Config.from_bundle(self.regime_thresholds, self.entry_probability)

    def signal_model(self) -> SignalModel | None:
        return SignalModel.from_dict(self.signal) if self.signal else None

    def reference(self) -> FeatureReference | None:
        return FeatureReference.from_dict(self.drift_reference) if self.drift_reference else None


def rule_based_bundle(*, reason: str = "default", slippage: SlippageModel | None = None) -> ChampionBundle:
    """Safe settings that need no training data: the institutional regime cut-offs and the regime filter alone."""
    return ChampionBundle(
        version="v0",
        created_at=utc_iso(),
        regime_thresholds=DEFAULT_THRESHOLDS.to_dict(),
        slippage=slippage or SlippageModel(updated_at=utc_iso()),
        data={"reason": reason},
        metrics={},
    )


def sign_bundle(bundle: ChampionBundle, key: bytes) -> ChampionBundle:
    bundle.signature = store.sign(bundle.to_payload(), key)
    return bundle


def verify_bundle(bundle: ChampionBundle, key: bytes) -> bool:
    return store.verify(bundle.to_payload(), bundle.signature, key)


def save_bundle(path: Path, bundle: ChampionBundle) -> Path:
    """Write the bundle with the signature it carries, unchanged."""
    return store.write_document(path, bundle.to_payload(), bundle.signature)


def read_bundle(path: Path, key: bytes) -> ChampionBundle:
    payload = store.read_signed(path, key)
    try:
        return ChampionBundle.from_payload(payload, store.sign(payload, key))
    except (TypeError, ValueError, KeyError) as exc:
        raise ModelIntegrityError(f"{Path(path).name} does not hold a valid model") from exc


class ProcessLearner:
    """Re-estimate slippage from fills.

    A paper fill's price is computed by the simulator from the quote and an assumed slippage, so
    measuring it against that same assumption tells nothing new. Only fills tagged as coming from a
    broker move the estimate; paper fills are counted and left out.
    """

    def __init__(self, log_path: Path) -> None:
        self.log_path = Path(log_path)

    def calibrate(self, assumed_slip_bps: float = 5.0) -> SlippageModel:
        fills = read_fill_events(self.log_path)
        residuals: list[float] = []
        simulated = 0
        for payload in fills:
            if str(payload.get("venue") or "paper") != "broker":
                simulated += 1
                continue
            try:
                price = float(payload.get("price") or 0)
                quote = float(payload.get("quote") or 0)
            except (TypeError, ValueError):
                continue
            if price <= 0 or quote <= 0:
                continue
            side = str(payload.get("side") or "buy")
            actual = (price / quote - 1.0) * 10_000.0 if side == "buy" else (1.0 - price / quote) * 10_000.0
            residuals.append(actual - assumed_slip_bps)
        if not residuals:
            return SlippageModel(mean_slip_bps=assumed_slip_bps, updated_at=utc_iso(), simulated_fills=simulated)
        count = len(residuals)
        mean_res = sum(residuals) / count
        var = sum((r - mean_res) ** 2 for r in residuals) / max(1, count - 1)
        weight = count / (count + BROKER_PRIOR_WEIGHT)
        return SlippageModel(
            mean_slip_bps=assumed_slip_bps + weight * mean_res,
            std_slip_bps=var**0.5,
            n=count,
            updated_at=utc_iso(),
            simulated_fills=simulated,
        )


class PromotionGate:
    def __init__(self, models_dir: Path, key: bytes | None = None) -> None:
        self.models_dir = Path(models_dir)
        self.models_dir.mkdir(parents=True, exist_ok=True)
        self.key = key if key is not None else store.load_key(self.models_dir)
        self.champion_path = self.models_dir / CHAMPION_FILE
        self.quarantine_dir = self.models_dir / "quarantine"
        self.quarantine_dir.mkdir(parents=True, exist_ok=True)
        self._retire_legacy_pickle()

    def _retire_legacy_pickle(self) -> None:
        """A champion.pkl from an older version is moved aside unread. Pickle is never loaded."""
        legacy = self.models_dir / LEGACY_CHAMPION
        if legacy.exists():
            legacy.replace(self.quarantine_dir / f"{LEGACY_CHAMPION}.retired.{int(time.time())}")
            log.warning("retired a legacy pickle champion without reading it")

    def load_champion(self) -> ChampionBundle:
        if not self.champion_path.exists():
            bundle = sign_bundle(rule_based_bundle(reason="first_run"), self.key)
            self.save_champion(bundle)
            return bundle
        return read_bundle(self.champion_path, self.key)

    def mark_reviewed(self) -> None:
        """Touch the champion after a completed monthly run so its age means "last reviewed"."""
        try:
            os.utime(self.champion_path)
        except OSError:
            pass

    def reset_champion(self, reason: str) -> ChampionBundle:
        """Quarantine an unreadable or tampered champion and start again from rule-based settings."""
        if self.champion_path.exists():
            self.quarantine(self.champion_path, reason)
            self.champion_path.unlink()
        return self.load_champion()

    def save_champion(self, bundle: ChampionBundle) -> Path:
        if not bundle.signature:
            sign_bundle(bundle, self.key)
        elif not verify_bundle(bundle, self.key):
            raise ModelIntegrityError("refuse to overwrite the champion with a bundle that fails its HMAC")
        return save_bundle(self.champion_path, bundle)

    def save_challenger(self, bundle: ChampionBundle) -> Path:
        if not bundle.signature:
            sign_bundle(bundle, self.key)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
        return save_bundle(self.models_dir / f"challenger_{stamp}.json", bundle)

    def quarantine(self, path: Path, reason: str) -> Path:
        dest = self.quarantine_dir / f"{Path(path).stem}_{time.time_ns()}.json"
        dest.write_bytes(Path(path).read_bytes())
        dest.with_suffix(".reason.txt").write_text(reason + "\n", encoding="utf-8")
        return dest

    def maybe_promote(
        self,
        challenger: ChampionBundle,
        *,
        harness_ok: bool,
        champion_metrics: Mapping[str, float] | None = None,
    ) -> dict[str, Any]:
        """Promote only when the challenger beats the champion on the same out-of-sample folds.

        ``champion_metrics`` come from scoring the champion in this run. With none, nothing is promoted.
        """
        path = self.save_challenger(challenger)
        if not challenger.signature or not verify_bundle(challenger, self.key):
            self.quarantine(path, "signature_failed")
            return {"promoted": False, "reason": "signature_failed", "path": str(path)}
        if not harness_ok:
            self.quarantine(path, "replay_harness_failed")
            return {"promoted": False, "reason": "replay_harness_failed", "path": str(path)}
        if challenger.source == "rule_based":
            return {"promoted": False, "reason": "rule_based_challenger", "path": str(path)}
        if champion_metrics is None:
            return {"promoted": False, "reason": "champion_not_scored", "path": str(path)}
        ch_cal = float(challenger.metrics.get("calmar", 0.0))
        ch_dd = float(challenger.metrics.get("max_dd", 1.0))
        cp_cal = float(champion_metrics.get("calmar", 0.0))
        cp_dd = float(champion_metrics.get("max_dd", 1.0))
        if float(challenger.metrics.get("trades", 0.0)) < MIN_TRADES:
            return {"promoted": False, "reason": "too_few_trades", "path": str(path)}
        if ch_cal <= 0.0:
            self.quarantine(path, f"oos calmar {ch_cal:.4f} is not positive")
            return {"promoted": False, "reason": "non_positive_calmar", "path": str(path)}
        if ch_dd > cp_dd + 1e-12:
            self.quarantine(path, f"max drawdown {ch_dd:.4f} > champion {cp_dd:.4f}")
            return {"promoted": False, "reason": "maxdd_regression", "path": str(path)}
        if ch_cal <= cp_cal:
            self.quarantine(path, f"calmar {ch_cal:.4f} <= champion {cp_cal:.4f}")
            return {"promoted": False, "reason": "calmar_not_improved", "path": str(path)}
        self.save_champion(challenger)
        return {"promoted": True, "reason": "beat_champion", "path": str(self.champion_path), "challenger": str(path)}


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def _risk_for(config: Config, slip: SlippageModel) -> dict[str, float]:
    """Limits the champion may set. They can sit anywhere in a bounded band and never above the desk's own caps."""
    cap = MAX_SLIP_CAP
    if slip.n >= 30:
        cap = _clamp(slip.mean_slip_bps + 3.0 * slip.std_slip_bps, 10.0, MAX_SLIP_CAP)
    return {"vol_spike": _clamp(config.atr_spike, *SPIKE_RANGE), "max_slip_bps": cap}


def _fill_check(trips: list[RoundTrip], history: QuoteHistory, signal: SignalModel | None) -> dict[str, Any]:
    """Does the calibrated probability match how real logged round trips turned out? Reported, not a gate."""
    report: dict[str, Any] = {"round_trips": len(trips), "simulated": sum(1 for t in trips if t.simulated)}
    if not trips:
        return report
    wins = sum(1 for trip in trips if trip.net_return > 0)
    report["win_rate"] = wins / len(trips)
    if signal is None:
        return report
    probs: list[float] = []
    outcomes: list[int] = []
    for trip in trips:
        bars = [bar for bar in history.load(trip.symbol) if bar.date < trip.entry_bar]
        row = snapshot(bars)
        if row is None:
            continue
        probs.append(signal.probability(row.values, row.regime))
        outcomes.append(1 if trip.net_return > 0 else 0)
    if probs:
        report["scored"] = len(probs)
        report["mean_probability"] = sum(probs) / len(probs)
        report["realized_rate"] = sum(outcomes) / len(outcomes)
        report["brier"] = sum((p - y) ** 2 for p, y in zip(probs, outcomes)) / len(probs)
    return report


def monthly_retrain(*, models_dir: Path, log_path: Path, history_dir: Path | None = None) -> dict[str, Any]:
    models_dir = Path(models_dir)
    gate = PromotionGate(models_dir)
    reset = ""
    try:
        champion = gate.load_champion()
    except ModelIntegrityError as exc:
        reset = str(exc)
        log.error("champion failed verification; resetting to rule-based: %s", exc)
        champion = gate.reset_champion("integrity_failed")
    history = QuoteHistory(history_dir if history_dir is not None else models_dir.parent / "quote_history")
    slip = ProcessLearner(log_path).calibrate()
    trips = round_trips(read_fill_events(log_path))
    dataset = build_dataset(history)
    folds = make_folds(dataset) if len(dataset.samples) >= MIN_ROWS else []
    base: dict[str, Any] = {
        "slippage": slip.to_dict(),
        "rows": len(dataset.samples),
        "symbols": len(dataset.symbols),
        "min_rows": MIN_ROWS,
        "folds": len(folds),
        "champion_reset": reset,
        "fills": {"round_trips": len(trips), "simulated": sum(1 for t in trips if t.simulated)},
    }
    if len(folds) < 2:
        gate.mark_reviewed()
        champion_view = {"mode": "rule_based" if champion.source == "rule_based" else champion.source, "version": champion.version}
        return {
            **base,
            "promoted": False,
            "reason": "insufficient_data",
            "harness_ok": None,
            "harness_error": "",
            "challenger_metrics": {},
            "champion": champion_view,
            "note": f"{len(dataset.samples)} labelled rows from stored real bars; {MIN_ROWS} needed. Champion keeps its settings.",
        }

    config, model, info, reference_rows = final_fit(dataset)
    challenger_run = walk_forward(dataset, folds)
    champion_run = walk_forward(dataset, folds, fixed=champion.config())
    reference = FeatureReference.build(reference_rows, FEATURE_NAMES) if reference_rows else None
    first_rank = min(dataset.ranks.values()) if dataset.ranks else 0
    last_rank = max(dataset.ranks.values()) if dataset.ranks else 0
    dates = sorted(dataset.ranks, key=dataset.ranks.get)  # type: ignore[arg-type]
    challenger = ChampionBundle(
        version=f"v{int(time.time())}",
        created_at=utc_iso(),
        regime_thresholds=config.thresholds().to_dict(),
        slippage=slip,
        risk=_risk_for(config, slip),
        entry_probability=config.p_enter,
        signal=model.to_dict() if model else None,
        drift_reference=reference.to_dict() if reference else None,
        source="trained" if model else "tuned_rules",
        data={
            "rows": len(dataset.samples),
            "symbols": dataset.symbols,
            "first_date": dates[0] if dates else "",
            "last_date": dates[-1] if dates else "",
            "horizon": dataset.horizon,
            "ranks": [first_rank, last_rank],
            "fit": info,
            "fills": _fill_check(trips, history, model),
        },
        metrics={**challenger_run.metrics, "oos_rows": float(challenger_run.oos_rows), "folds": float(challenger_run.folds)},
    )
    harness_ok, harness_error = False, ""
    try:
        harness_ok = all(value == "PASS" for value in _run_suites_af().values())
    except Exception as exc:  # noqa: BLE001
        harness_error = str(exc)
    sign_bundle(challenger, gate.key)
    decision = gate.maybe_promote(challenger, harness_ok=harness_ok, champion_metrics=champion_run.metrics)
    gate.mark_reviewed()
    return {
        **base,
        **decision,
        "harness_ok": harness_ok,
        "harness_error": harness_error,
        "challenger_metrics": challenger.metrics,
        "champion_metrics": champion_run.metrics,
        "challenger_configs": challenger_run.configs,
        "fill_check": challenger.data["fills"],
    }


def _run_suites_af() -> dict[str, str]:
    os.environ["PAPER_TRADER_TEST_HARNESS"] = "1"
    harness = ReplayHarness()
    try:
        suite_a_idempotency_ghost_fill(harness)
        suite_b_flash_crash(harness)
        h2 = ReplayHarness()
        try:
            suite_c_crash_recovery(h2)
        finally:
            h2.close()
        suite_d_next_open_and_bar_burn()
        suite_e_session_boundaries()
        h3 = ReplayHarness()
        try:
            suite_f_walk_forward_economic(h3)
        finally:
            h3.close()
    finally:
        harness.close()
    return {k: "PASS" for k in "ABCDEF"}


def pid_alive(pid: int) -> bool:
    """True when a process with this id is running. Never signals the process."""
    if pid <= 0:
        return False
    if os.name == "nt":
        import ctypes

        handle = ctypes.windll.kernel32.OpenProcess(0x1000, False, int(pid))  # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return False
        ctypes.windll.kernel32.CloseHandle(handle)
        return True
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def lock_holder(lock: Path) -> int:
    """PID written on the lock's first line, or 0 for an old timestamp-only lock."""
    try:
        first = lock.read_text(encoding="utf-8", errors="ignore").strip().splitlines()[0]
        return int(first)
    except (OSError, IndexError, ValueError):
        return 0


def run_monthly_job(root: Path) -> dict[str, Any]:
    """Lockfile-protected monthly entrypoint. The lock's first line is this process id so
    Erase / Stop can end it; a lock whose process is gone is taken over at once."""
    root = Path(root)
    lock = root / LOCK_NAME
    if lock.exists():
        age = time.time() - lock.stat().st_mtime
        holder = lock_holder(lock)
        held = age < 3600 and (pid_alive(holder) if holder else True)
        if held and holder != os.getpid():
            return {"ok": False, "reason": "lockfile_held", "age_sec": age, "pid": holder}
    lock.write_text(f"{os.getpid()}\n{utc_iso()}\n", encoding="utf-8")
    try:
        models = root / "models"
        log_path = root / "event_log.jsonl"
        if not log_path.exists():
            # Prefer desk state sibling
            alt = root / "paper_state.json"
            if alt.exists():
                log_path = alt.with_name("event_log.jsonl")
        result = monthly_retrain(models_dir=models, log_path=log_path)
        result["ok"] = True
        result["ts"] = utc_iso()
        return result
    finally:
        try:
            lock.unlink()
        except OSError:
            pass

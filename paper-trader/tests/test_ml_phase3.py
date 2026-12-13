"""Phase 3: point-in-time features, purged walk-forward, signed JSON models, calibration, drift, live wiring.

The bar series below are test fixtures only. Production training reads stored real bars.
"""

from __future__ import annotations

import tests.quiet_logs  # noqa: F401
import json
import math
import os
import pickle
import random
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest import mock

os.environ["PAPER_TRADER_TEST_HARNESS"] = "1"

from paper_trader import learn, quotes
from paper_trader.ml_pipeline import drift, features, store, training, validation
from paper_trader.ml_pipeline.calibration import (
    IsotonicCalibrator,
    PlattCalibrator,
    calibrator_from_dict,
    fit_calibrator,
    log_loss,
)
from paper_trader.ml_pipeline.history import QuoteHistory, RoundTrip, attach_history, round_trips
from paper_trader.ml_pipeline.live import LiveChampion
from paper_trader.ml_pipeline.pipeline import (
    ChampionBundle,
    ProcessLearner,
    PromotionGate,
    SlippageModel,
    monthly_retrain,
    read_bundle,
    rule_based_bundle,
    sign_bundle,
    verify_bundle,
)
from paper_trader.ml_pipeline.signal_model import LogisticModel
from paper_trader.model import Bar
from paper_trader.regime import RegimeThresholds, classify, label_regime
from paper_trader.risk_gate import RiskConfig, RiskGate, apply_live_parameters
from paper_trader.stats import deflated_hit_rate, expected_max_normal

ROOT = Path(__file__).resolve().parents[1]


def weekdays(count: int, start: date = date(2021, 1, 4)) -> list[str]:
    out: list[str] = []
    day = start
    while len(out) < count:
        if day.weekday() < 5:
            out.append(day.isoformat())
        day += timedelta(days=1)
    return out


def make_series(count: int, seed: int, persistence: float = 0.85, price: float = 100.0) -> list[Bar]:
    """Daily bars whose drift persists, so a model has something real to find."""
    rng = random.Random(seed)
    drift_now = 0.0
    bars: list[Bar] = []
    for day in weekdays(count):
        drift_now = persistence * drift_now + rng.gauss(0, 0.004)
        move = drift_now + rng.gauss(0, 0.006)
        open_ = price * (1 + rng.gauss(0, 0.002))
        close = price * (1 + move)
        high = max(open_, close) * (1 + abs(rng.gauss(0, 0.003)))
        low = min(open_, close) * (1 - abs(rng.gauss(0, 0.003)))
        bars.append(Bar(day, open_, high, low, close, 1_000_000 * (1 + rng.random())))
        price = close
    return bars


class FeatureTests(unittest.TestCase):
    def test_features_are_point_in_time(self) -> None:
        bars = make_series(220, 1)
        full = features.feature_rows(bars)
        self.assertGreater(len(full), 100)
        for cut in (90, 130, 219):
            part = features.feature_rows(bars[:cut])
            for row in part:
                twin = next(item for item in full if item.index == row.index)
                self.assertEqual(row.values, twin.values, f"row {row.index} changed when later bars were added")
                self.assertEqual(row.regime, twin.regime)

    def test_changing_the_future_never_changes_the_past(self) -> None:
        bars = make_series(200, 2)
        base = features.feature_rows(bars)
        edited = bars[:150] + [Bar(b.date, b.open * 1.5, b.high * 1.6, b.low * 1.4, b.close * 1.5, b.volume * 9) for b in bars[150:]]
        after = features.feature_rows(edited)
        keep = {row.index: row.values for row in base if row.index < 150}
        for row in after:
            if row.index < 150:
                self.assertEqual(row.values, keep[row.index])

    def test_label_uses_the_next_open_and_names_where_it_ends(self) -> None:
        bars = make_series(60, 3)
        labels = features.forward_labels(bars, horizon=5)
        label = labels[10]
        self.assertEqual(label.end, 15)
        self.assertAlmostEqual(label.forward_return, bars[15].close / bars[11].open - 1.0)
        self.assertNotIn(len(bars) - 1, labels)

    def test_scaler_and_encoder_are_fitted_on_the_training_fold_only(self) -> None:
        bars = make_series(260, 4)
        rows = features.feature_rows(bars)
        train, test = rows[:100], rows[100:140]
        scaler_before = features.Scaler().fit([row.values for row in train])
        shifted = [features.FeatureRow(r.index, r.date, tuple(v + 50.0 for v in r.values), r.regime) for r in test]
        fold = features.build_fold_matrices(train, shifted)
        self.assertEqual(fold.scaler.mean, scaler_before.mean)
        self.assertEqual(fold.scaler.scale, scaler_before.scale)
        again = features.build_fold_matrices(train, test)
        self.assertEqual(fold.train_x, again.train_x)
        self.assertGreater(max(abs(v) for row in fold.test_x for v in row[: len(features.FEATURE_NAMES)]), 4.9)

    def test_an_unseen_regime_encodes_as_zeros(self) -> None:
        encoder = features.RegimeEncoder().fit(["TREND", "RANGE"])
        self.assertEqual(encoder.transform(["SHOCK"]), [[0.0, 0.0]])


class ValidationTests(unittest.TestCase):
    def labels(self, count: int, horizon: int = 5) -> dict[int, int]:
        return {index: index + horizon for index in range(count)}

    def test_walk_forward_folds_never_leak_and_move_forward(self) -> None:
        ends = self.labels(400)
        folds = validation.walk_forward_folds(list(range(400)), ends, n_splits=4, min_train=120, embargo=2)
        self.assertEqual(len(folds), 4)
        previous_end = -1
        for fold in folds:
            self.assertTrue(validation.never_leaks(fold, ends, embargo=2))
            self.assertGreater(fold.test[0], previous_end)
            previous_end = fold.test[-1]
            self.assertLess(max(fold.train), fold.test[0] - 5)
        self.assertEqual(folds[-1].test[-1], 399)

    def test_purge_removes_rows_whose_label_reaches_into_the_test_window(self) -> None:
        ends = self.labels(100)
        kept = validation.purge_train(range(0, 60), ends, test_start=50, test_end=70, embargo=2)
        self.assertEqual(max(kept), 42)
        self.assertNotIn(46, kept)

    def test_purge_also_drops_the_embargo_after_a_window(self) -> None:
        ends = self.labels(100)
        kept = validation.purge_train(range(0, 100), ends, test_start=40, test_end=50, embargo=3)
        self.assertNotIn(52, kept)
        self.assertIn(54, kept)
        self.assertNotIn(36, kept)

    def test_too_little_data_gives_no_folds(self) -> None:
        self.assertEqual(validation.walk_forward_folds(list(range(100)), self.labels(100), n_splits=4, min_train=120), [])

    def test_calmar_and_drawdown(self) -> None:
        up = [0.001] * 252
        self.assertGreater(validation.calmar_ratio(up), 0)
        down = [-0.001] * 252
        self.assertLess(validation.calmar_ratio(down), 0)
        dip = [0.01] * 100 + [-0.2] + [0.01] * 100
        self.assertAlmostEqual(validation.max_drawdown(validation.equity_curve(dip)), 0.2, places=6)
        self.assertEqual(validation.calmar_ratio([]), 0.0)

    def test_deflated_hit_rate_pays_for_the_search(self) -> None:
        single = deflated_hit_rate(30, 40, 1)
        many = deflated_hit_rate(30, 40, 40)
        self.assertEqual(single["luck"], 0.0)
        self.assertGreater(many["luck"], 0.05)
        self.assertLess(many["deflated"], single["deflated"])
        self.assertGreater(many["p"], single["p"])
        self.assertAlmostEqual(expected_max_normal(2), 0.5642, delta=0.08)
        self.assertEqual(validation.expected_max_normal(1), 0.0)

    def test_portfolio_returns_average_by_date(self) -> None:
        series = {"A": {"2024-01-02": 0.02, "2024-01-03": 0.0}, "B": {"2024-01-02": 0.0}}
        self.assertEqual(validation.portfolio_returns(series), [0.01, 0.0])


class CalibrationTests(unittest.TestCase):
    def overconfident(self, count: int = 600) -> tuple[list[float], list[int]]:
        rng = random.Random(7)
        scores, labels = [], []
        for _ in range(count):
            z = rng.gauss(0, 1.0)
            true_p = 1 / (1 + math.exp(-0.4 * z))
            scores.append(z * 3.0)
            labels.append(1 if rng.random() < true_p else 0)
        return scores, labels

    def test_platt_fixes_an_overconfident_score(self) -> None:
        scores, labels = self.overconfident()
        raw = [1 / (1 + math.exp(-s)) for s in scores]
        platt = PlattCalibrator().fit(scores, labels)
        fixed = [platt.predict(s) for s in scores]
        self.assertLess(log_loss(fixed, labels), log_loss(raw, labels))
        self.assertLess(platt.slope, 0.5)

    def test_isotonic_is_monotone_and_round_trips(self) -> None:
        scores, labels = self.overconfident()
        iso = IsotonicCalibrator().fit(scores, labels)
        outputs = [iso.predict(s) for s in sorted(scores)]
        self.assertTrue(all(a <= b + 1e-12 for a, b in zip(outputs, outputs[1:])))
        again = calibrator_from_dict(json.loads(json.dumps(iso.to_dict())))
        self.assertAlmostEqual(again.predict(0.3), iso.predict(0.3))
        platt = calibrator_from_dict(PlattCalibrator(0.5, 0.1).to_dict())
        self.assertAlmostEqual(platt.predict(1.0), 1 / (1 + math.exp(-0.6)))

    def test_small_samples_use_platt_and_large_ones_may_use_either(self) -> None:
        scores, labels = self.overconfident(120)
        _cal, report = fit_calibrator(scores, labels)
        self.assertEqual(report["kind"], "platt")
        scores, labels = self.overconfident(800)
        _cal, report = fit_calibrator(scores, labels)
        self.assertIn(report["kind"], ("platt", "isotonic"))
        self.assertLess(report["holdout_ece"], 0.2)

    def test_logistic_model_learns_a_clear_signal_and_is_deterministic(self) -> None:
        rng = random.Random(3)
        rows = [[rng.gauss(0, 1), rng.gauss(0, 1)] for _ in range(300)]
        labels = [1 if row[0] + 0.1 * rng.gauss(0, 1) > 0 else 0 for row in rows]
        one = LogisticModel(("a", "b")).fit(rows, labels)
        two = LogisticModel(("a", "b")).fit(rows, labels)
        self.assertEqual(one.weights, two.weights)
        self.assertGreater(one.weights[0], 1.0)
        self.assertLess(abs(one.weights[1]), abs(one.weights[0]) / 3)
        hits = sum((one.score(row) > 0) == bool(y) for row, y in zip(rows, labels))
        self.assertGreater(hits / len(rows), 0.9)


class DriftTests(unittest.TestCase):
    def test_psi_is_small_for_the_same_distribution_and_large_for_a_shift(self) -> None:
        rng = random.Random(5)
        reference = [rng.gauss(0, 1) for _ in range(2000)]
        same = [rng.gauss(0, 1) for _ in range(500)]
        shifted = [rng.gauss(1.5, 1) for _ in range(500)]
        self.assertLess(drift.psi(reference, same), drift.PSI_AMBER)
        self.assertGreater(drift.psi(reference, shifted), drift.PSI_RED)

    def test_ks_statistic_and_pvalue(self) -> None:
        self.assertEqual(drift.ks_statistic([1, 2, 3], [4, 5, 6]), 1.0)
        self.assertEqual(drift.ks_statistic([1, 2, 3], [1, 2, 3]), 0.0)
        self.assertLess(drift.ks_pvalue(1.0, 200, 200), 1e-6)
        self.assertGreater(drift.ks_pvalue(0.02, 200, 200), 0.9)

    def test_report_flags_a_moved_market_and_refuses_to_pass_a_thin_sample(self) -> None:
        calm = features.feature_rows(make_series(400, 11))
        reference = drift.FeatureReference.build(calm)
        again = drift.FeatureReference.from_dict(json.loads(json.dumps(reference.to_dict())))
        self.assertEqual(again.edges, reference.edges)
        quiet = drift.drift_report(again, random.Random(1).sample(calm, 60))
        self.assertIn(quiet["status"], ("GREEN", "AMBER"))
        wild = features.feature_rows(make_series(400, 12, persistence=0.0, price=100.0))
        wild = [
            features.FeatureRow(r.index, r.date, tuple(v * 3.0 + 0.5 for v in r.values), r.regime) for r in wild
        ]
        self.assertEqual(drift.drift_report(again, wild[-60:])["status"], "RED")
        thin = drift.drift_report(again, calm[-5:])
        self.assertEqual(thin["status"], "insufficient")


class StoreTests(unittest.TestCase):
    def test_signed_json_round_trip_and_tamper_detection(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            key = store.load_key(Path(folder))
            path = Path(folder) / "model.json"
            store.write_signed(path, {"a": 1, "b": [1.5, 2]}, key)
            self.assertEqual(store.read_signed(path, key), {"a": 1, "b": [1.5, 2]})
            path.write_text(path.read_text().replace("1.5", "9.5"), encoding="utf-8")
            with self.assertRaises(store.ModelIntegrityError):
                store.read_signed(path, key)

    def test_wrong_key_and_missing_signature_are_refused(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "model.json"
            store.write_signed(path, {"a": 1}, b"k" * 32)
            with self.assertRaises(store.ModelIntegrityError):
                store.read_signed(path, b"x" * 32)
            path.write_text(json.dumps({"payload": {"a": 1}}), encoding="utf-8")
            with self.assertRaises(store.ModelIntegrityError):
                store.read_signed(path, b"k" * 32)

    def test_a_pickle_is_never_executed(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            marker = Path(folder) / "ran"

            class Evil:
                def __reduce__(self):
                    return (marker.write_text, ("pwned",))

            path = Path(folder) / "model.json"
            path.write_bytes(pickle.dumps(Evil()))
            with self.assertRaises(store.ModelIntegrityError):
                store.read_signed(path, b"k" * 32)
            self.assertFalse(marker.exists())

    def test_nan_cannot_be_signed(self) -> None:
        with self.assertRaises(ValueError):
            store.canonical({"x": float("nan")})

    def test_key_is_created_once_and_reused(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            first = store.load_key(Path(folder))
            self.assertEqual(first, store.load_key(Path(folder)))
            self.assertEqual(len(first), 32)
            with self.assertRaises(store.ModelIntegrityError):
                store.load_key(Path(folder) / "elsewhere", create=False)

    def test_key_can_come_from_the_environment(self) -> None:
        with tempfile.TemporaryDirectory() as folder, mock.patch.dict(os.environ, {store.KEY_ENV: "ab" * 16}):
            self.assertEqual(store.load_key(Path(folder)), bytes.fromhex("ab" * 16))
            self.assertFalse((Path(folder) / store.KEY_FILE).exists())


class HistoryTests(unittest.TestCase):
    def test_record_merges_dedupes_and_drops_bad_bars(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            hist = QuoteHistory(Path(folder) / "quote_history")
            (Path(folder) / "quote_history").mkdir()
            a = Bar("2024-01-02", 10, 11, 9, 10.5, 100)
            b = Bar("2024-01-03", 10.5, 12, 10, 11, 100)
            broken = Bar("2024-01-04", 10, 9, 11, 10, 100)
            self.assertEqual(hist.record("AAPL", [b, a, broken]), 2)
            revised = Bar("2024-01-03", 10.5, 12, 10, 11.5, 150)
            self.assertEqual(hist.record("AAPL", [revised]), 2)
            loaded = hist.load("AAPL")
            self.assertEqual([bar.date for bar in loaded], ["2024-01-02", "2024-01-03"])
            self.assertEqual(loaded[1].close, 11.5)
            self.assertEqual(hist.symbols(), ["AAPL"])
            self.assertEqual(hist.load("MISSING"), [])

    def test_sink_stores_real_loads_and_never_today(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / "quote_history").mkdir()
            hist = attach_history(Path(folder) / "quote_history")
            bars = make_series(60, 9)
            today = date.today().isoformat()
            bars = bars[:-1] + [Bar(today, 1, 2, 1, 1.5, 10)]
            payload = {
                "symbol": "XYZ",
                "frame": "1D",
                "bars": [
                    {"date": b.date, "open": b.open, "high": b.high, "low": b.low, "close": b.close, "volume": b.volume}
                    for b in bars
                ],
                "as_of": 0,
                "price": 1,
                "exchange": "",
            }
            try:
                with mock.patch.object(quotes, "fetch_frame", return_value=payload):
                    quotes.load_bars("XYZ")
            finally:
                quotes.set_history_sink(None)
            stored = hist.load("XYZ")
            self.assertEqual(len(stored), 59)
            self.assertNotIn(today, [bar.date for bar in stored])

    def test_a_failing_sink_never_breaks_a_quote(self) -> None:
        payload = {
            "bars": [
                {"date": b.date, "open": b.open, "high": b.high, "low": b.low, "close": b.close, "volume": b.volume}
                for b in make_series(60, 10)
            ]
        }
        quotes.set_history_sink(lambda *_: (_ for _ in ()).throw(RuntimeError("disk")))
        try:
            with mock.patch.object(quotes, "fetch_frame", return_value=payload):
                self.assertEqual(len(quotes.load_bars("XYZ")), 60)
        finally:
            quotes.set_history_sink(None)

    def test_round_trips_pair_buys_with_sells(self) -> None:
        fills = [
            {"symbol": "A", "side": "buy", "qty": 10, "price": 100, "fee": 1.0, "bar": "2024-01-03"},
            {"symbol": "A", "side": "buy", "qty": 10, "price": 110, "fee": 1.0, "bar": "2024-01-04"},
            {"symbol": "A", "side": "sell", "qty": 20, "price": 120, "fee": 2.0, "bar": "2024-01-10"},
            {"symbol": "B", "side": "sell", "qty": 5, "price": 50, "bar": "2024-01-10"},
        ]
        trips = round_trips(fills)
        self.assertEqual(len(trips), 1)
        trip = trips[0]
        self.assertEqual(trip.entry_price, 105.0)
        self.assertEqual(trip.entry_bar, "2024-01-03")
        self.assertAlmostEqual(trip.net_return, ((120 - 105) * 20 - 4.0) / (105 * 20))
        self.assertTrue(trip.simulated)


class RegimeAndRiskTests(unittest.TestCase):
    def test_thresholds_change_the_label(self) -> None:
        self.assertEqual(label_regime(30.0, 0.5, 1.6, RegimeThresholds()), "TREND")
        self.assertEqual(label_regime(30.0, 0.5, 1.6, RegimeThresholds(atr_spike=1.5)), "SHOCK")
        self.assertEqual(label_regime(18.0, 0.5, 1.0, RegimeThresholds()), "RANGE")
        self.assertEqual(label_regime(18.0, 0.5, 1.0, RegimeThresholds(adx_trend=15.0)), "TREND")

    def test_out_of_range_thresholds_are_ignored(self) -> None:
        cuts = RegimeThresholds.from_mapping({"atr_spike": 99.0, "adx_trend": float("nan"), "atr_rank_low": "x", "adx_bogus": 1})
        self.assertEqual(cuts, RegimeThresholds())
        self.assertEqual(RegimeThresholds.from_mapping({"atr_spike": 1.6}).atr_spike, 1.6)
        self.assertEqual(RegimeThresholds.from_mapping(None), RegimeThresholds())

    def test_classify_reads_the_champion_thresholds(self) -> None:
        bars = make_series(200, 21)
        base = classify(bars)
        spike = base["atr_spike"]
        tight = classify(bars, {"atr_spike": max(1.3, min(4.0, spike - 0.05))}) if spike else base
        self.assertEqual(tight["allow_entry"], False if spike and spike - 0.05 >= 1.3 else base["allow_entry"])
        self.assertEqual(classify(bars, None)["regime"], base["regime"])

    def test_champion_can_move_vol_spike_in_a_band_and_only_tighten_slippage(self) -> None:
        class Live:
            vol_spike = 1.7
            max_slip_bps = 20.0

        config = apply_live_parameters(RiskConfig(), Live())
        self.assertEqual(config.vol_spike, 1.7)
        self.assertEqual(config.max_slip_bps, 20.0)
        self.assertEqual(config.dd_max, RiskConfig().dd_max)

        class Loose:
            vol_spike = 9.0
            max_slip_bps = 500.0

        loose = apply_live_parameters(RiskConfig(), Loose())
        self.assertEqual(loose.vol_spike, 3.0)
        self.assertEqual(loose.max_slip_bps, 50.0)
        gate = RiskGate()
        gate.apply_live(Live())
        self.assertEqual(gate.config.vol_spike, 1.7)


class DeflationInLearnTests(unittest.TestCase):
    def test_best_of_many_needs_more_than_a_good_looking_rate(self) -> None:
        book = {"Squeeze 14": {"seen": 10, "matched": 8}}
        self.assertEqual(learn.choose(book, "default")[0], "Squeeze 14")
        self.assertEqual(learn.choose(book, "default", trials=40)[0], "default")
        strong = {"Squeeze 14": {"seen": 400, "matched": 260}}
        self.assertEqual(learn.choose(strong, "default", trials=40)[0], "Squeeze 14")

    def test_fit_reports_how_many_readings_competed(self) -> None:
        lesson = learn.fit(make_series(120, 5))
        self.assertGreater(lesson["trials"], 5)
        self.assertIn("deflated_rate", lesson)


class PromotionGateTests(unittest.TestCase):
    def make_gate(self, folder: str) -> PromotionGate:
        return PromotionGate(Path(folder) / "models")

    def challenger(self, gate: PromotionGate, **metrics: float) -> ChampionBundle:
        base = {"calmar": 1.5, "max_dd": 0.05, "trades": 80.0}
        base.update(metrics)
        bundle = rule_based_bundle()
        bundle.source = "trained"
        bundle.version = "v-test"
        bundle.metrics = base
        return sign_bundle(bundle, gate.key)

    def test_first_run_makes_a_signed_rule_based_champion_with_no_seeded_metrics(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            gate = self.make_gate(folder)
            champion = gate.load_champion()
            self.assertEqual(champion.source, "rule_based")
            self.assertEqual(champion.metrics, {})
            self.assertTrue(verify_bundle(champion, gate.key))
            self.assertTrue(gate.champion_path.name.endswith(".json"))

    def test_beating_the_champion_on_calmar_with_no_worse_drawdown_promotes(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            gate = self.make_gate(folder)
            gate.load_champion()
            ok = gate.maybe_promote(self.challenger(gate), harness_ok=True, champion_metrics={"calmar": 1.0, "max_dd": 0.06})
            self.assertTrue(ok["promoted"], ok)
            self.assertEqual(read_bundle(gate.champion_path, gate.key).version, "v-test")

    def test_each_failing_condition_blocks_promotion(self) -> None:
        cases = [
            ({"calmar": 0.9}, {"calmar": 1.0, "max_dd": 0.06}, True, "calmar_not_improved"),
            ({"max_dd": 0.09}, {"calmar": 1.0, "max_dd": 0.06}, True, "maxdd_regression"),
            ({"trades": 5.0}, {"calmar": 1.0, "max_dd": 0.06}, True, "too_few_trades"),
            ({"calmar": -0.1}, {"calmar": -0.5, "max_dd": 0.2}, True, "non_positive_calmar"),
            ({}, {"calmar": 1.0, "max_dd": 0.06}, False, "replay_harness_failed"),
            ({}, None, True, "champion_not_scored"),
        ]
        for metrics, champion_metrics, harness_ok, reason in cases:
            with self.subTest(reason=reason), tempfile.TemporaryDirectory() as folder:
                gate = self.make_gate(folder)
                before = gate.load_champion().version
                out = gate.maybe_promote(self.challenger(gate, **metrics), harness_ok=harness_ok, champion_metrics=champion_metrics)
                self.assertFalse(out["promoted"])
                self.assertEqual(out["reason"], reason)
                self.assertEqual(read_bundle(gate.champion_path, gate.key).version, before)

    def test_rule_based_challenger_never_replaces_anything(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            gate = self.make_gate(folder)
            gate.load_champion()
            bundle = sign_bundle(rule_based_bundle(), gate.key)
            out = gate.maybe_promote(bundle, harness_ok=True, champion_metrics={"calmar": -1.0, "max_dd": 0.5})
            self.assertEqual(out["reason"], "rule_based_challenger")

    def test_forged_signature_is_quarantined_not_repaired(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            gate = self.make_gate(folder)
            gate.load_champion()
            forged = self.challenger(gate)
            forged.metrics["calmar"] = 99.0
            out = gate.maybe_promote(forged, harness_ok=True, champion_metrics={"calmar": 0.0, "max_dd": 1.0})
            self.assertEqual(out["reason"], "signature_failed")
            self.assertTrue(any(gate.quarantine_dir.glob("*.json")))

    def test_tampered_champion_is_refused_and_can_be_reset(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            gate = self.make_gate(folder)
            gate.load_champion()
            gate.champion_path.write_text(gate.champion_path.read_text().replace('"rule_based"', '"trained"'), encoding="utf-8")
            with self.assertRaises(store.ModelIntegrityError):
                gate.load_champion()
            fresh = gate.reset_champion("test")
            self.assertEqual(fresh.source, "rule_based")

    def test_an_old_pickle_champion_is_moved_aside_without_being_loaded(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            models = Path(folder) / "models"
            models.mkdir()
            marker = Path(folder) / "ran"

            class Evil:
                def __reduce__(self):
                    return (marker.write_text, ("pwned",))

            (models / "champion.pkl").write_bytes(pickle.dumps(Evil()))
            gate = PromotionGate(models)
            gate.load_champion()
            self.assertFalse(marker.exists())
            self.assertFalse((models / "champion.pkl").exists())
            self.assertTrue(any(gate.quarantine_dir.glob("champion.pkl.retired.*")))

    def test_paper_fills_do_not_move_the_slippage_model_but_broker_fills_do(self) -> None:
        from paper_trader.event_log import EventLog

        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "event_log.jsonl"
            log = EventLog(path)
            for _ in range(5):
                log.append("FILL", {"symbol": "A", "side": "buy", "price": 100.5, "quote": 100.0, "qty": 1, "bar": "2024-01-02"})
            model = ProcessLearner(path).calibrate(5.0)
            self.assertEqual(model.n, 0)
            self.assertEqual(model.simulated_fills, 5)
            self.assertEqual(model.mean_slip_bps, 5.0)
            for _ in range(40):
                log.append("FILL", {"symbol": "A", "side": "buy", "price": 100.03, "quote": 100.0, "qty": 1, "bar": "2024-01-02", "venue": "broker"})
            moved = ProcessLearner(path).calibrate(5.0)
            self.assertEqual(moved.n, 40)
            self.assertLess(moved.mean_slip_bps, 5.0)
            self.assertGreater(moved.mean_slip_bps, 3.0)


class LiveChampionTests(unittest.TestCase):
    def test_defaults_without_a_champion_and_after_tamper(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            live = LiveChampion(Path(folder) / "models", ttl=0.0)
            self.assertEqual(live.current().source, "default")
            gate = PromotionGate(Path(folder) / "models")
            bundle = rule_based_bundle()
            bundle.regime_thresholds = RegimeThresholds(adx_trend=25.0, atr_spike=1.7).to_dict()
            bundle.risk = {"vol_spike": 1.7, "max_slip_bps": 30.0}
            bundle.source = "tuned_rules"
            bundle.version = "v9"
            gate.save_champion(sign_bundle(bundle, gate.key))
            params = live.current()
            self.assertEqual(params.version, "v9")
            self.assertEqual(params.regime.atr_spike, 1.7)
            self.assertEqual(params.max_slip_bps, 30.0)
            gate.champion_path.write_text(gate.champion_path.read_text().replace("1.7", "1.9"), encoding="utf-8")
            refused = live.current()
            self.assertEqual(refused.source, "default")
            self.assertTrue(refused.reasons[0].startswith("refused"))
            self.assertEqual(refused.regime, RegimeThresholds())


class SourceAuditTests(unittest.TestCase):
    def test_production_training_has_no_synthetic_bars_and_no_pickle(self) -> None:
        for name in ("pipeline.py", "training.py", "features.py", "validation.py", "history.py", "store.py", "live.py", "drift.py", "calibration.py", "signal_model.py"):
            text = (ROOT / "paper_trader" / "ml_pipeline" / name).read_text(encoding="utf-8")
            self.assertNotIn("make_bars", text, name)
            self.assertNotIn("import pickle", text, name)
            self.assertNotIn("pickle.load", text, name)


class EndToEndTests(unittest.TestCase):
    def fill_history(self, folder: Path, symbols: int = 2, bars: int = 420) -> QuoteHistory:
        hist = QuoteHistory(folder / "quote_history")
        (folder / "quote_history").mkdir()
        for index in range(symbols):
            hist.record(f"T{index}", make_series(bars, 100 + index))
        return hist

    def test_no_stored_history_falls_back_to_rule_based_and_changes_nothing(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            log = root / "event_log.jsonl"
            log.write_text("", encoding="utf-8")
            result = monthly_retrain(models_dir=root / "models", log_path=log)
            self.assertFalse(result["promoted"])
            self.assertEqual(result["reason"], "insufficient_data")
            self.assertEqual(result["rows"], 0)
            champion = PromotionGate(root / "models").load_champion()
            self.assertEqual(champion.source, "rule_based")

    def test_dataset_uses_only_stored_bars_and_labels_end_after_they_start(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            hist = self.fill_history(Path(folder), symbols=2, bars=260)
            data = training.build_dataset(hist)
            self.assertEqual(data.symbols, ["T0", "T1"])
            self.assertTrue(data.samples)
            for sample in data.samples:
                self.assertGreater(sample.label_end_rank, sample.rank)
            self.assertEqual(sorted(data.bars["T0"], key=lambda b: b.date), data.bars["T0"])
            empty = training.build_dataset(QuoteHistory(Path(folder) / "none"))
            self.assertEqual(empty.samples, [])

    def test_train_signal_is_calibrated_and_deterministic(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            data = training.build_dataset(self.fill_history(Path(folder), symbols=2, bars=420))
            model_a, info = training.train_signal(data.samples)
            model_b, _ = training.train_signal(data.samples)
            self.assertEqual(model_a.to_dict(), model_b.to_dict())
            self.assertIsNotNone(model_a.calibrator)
            self.assertIn(info["calibration"]["kind"], ("platt", "isotonic"))
            row = data.rows["T0"][-1]
            probability = model_a.probability(row.values, row.regime)
            self.assertTrue(0.0 < probability < 1.0)
            with self.assertRaises(training.InsufficientData):
                training.train_signal(data.samples[:30])

    def test_walk_forward_scores_champion_and_challenger_on_the_same_folds(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            data = training.build_dataset(self.fill_history(Path(folder), symbols=2, bars=420))
            folds = training.make_folds(data)
            self.assertGreaterEqual(len(folds), 2)
            label_end = data.label_end()
            for fold in folds:
                self.assertTrue(validation.never_leaks(fold, label_end, embargo=training.EMBARGO))
            fixed = training.walk_forward(data, folds, fixed=training.Config())
            again = training.walk_forward(data, folds, fixed=training.Config())
            self.assertEqual(fixed.metrics, again.metrics)
            self.assertEqual(fixed.folds, len(folds))
            for key in ("calmar", "max_dd", "sharpe", "trades", "days"):
                self.assertIn(key, fixed.metrics)

    def test_monthly_retrain_promotes_a_better_model_then_does_not_repromote_the_same_data(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            self.fill_history(root, symbols=5, bars=420)
            log = root / "event_log.jsonl"
            log.write_text("", encoding="utf-8")
            first = monthly_retrain(models_dir=root / "models", log_path=log)
            self.assertGreaterEqual(first["folds"], 2)
            self.assertTrue(first["harness_ok"], first["harness_error"])
            self.assertIn("calmar", first["champion_metrics"])
            self.assertEqual(first["reason"], "beat_champion", first)
            self.assertGreater(first["challenger_metrics"]["calmar"], first["champion_metrics"]["calmar"])
            gate = PromotionGate(root / "models")
            champion = gate.load_champion()
            self.assertEqual(champion.source, "trained")
            self.assertIsNotNone(champion.drift_reference)
            self.assertTrue(verify_bundle(champion, gate.key))
            self.assertFalse(list((root / "models").glob("*.pkl")))
            live = LiveChampion(root / "models", ttl=0.0).current()
            self.assertEqual(live.version, champion.version)
            self.assertEqual(live.entry_probability, champion.entry_probability)
            second = monthly_retrain(models_dir=root / "models", log_path=log)
            self.assertFalse(second["promoted"])
            self.assertIn(second["reason"], ("calmar_not_improved", "maxdd_regression"))
            self.assertEqual(gate.load_champion().version, champion.version)
            self.assertIn("calmar", second["champion_metrics"])


class DeskWiringTests(unittest.TestCase):
    def test_desk_applies_the_champion_to_regime_and_risk_and_reloads_after_a_retrain(self) -> None:
        from paper_trader.server import Desk

        with tempfile.TemporaryDirectory() as folder:
            state = Path(folder) / "paper_state.json"
            desk = Desk(state)
            try:
                self.assertEqual(desk.risk.config.vol_spike, RiskConfig().vol_spike)
                self.assertEqual(desk.champion.current().source, "default")
                gate = PromotionGate(Path(folder) / "models")
                bundle = rule_based_bundle()
                bundle.regime_thresholds = RegimeThresholds(atr_spike=1.6).to_dict()
                bundle.risk = {"vol_spike": 1.6, "max_slip_bps": 25.0}
                bundle.source = "tuned_rules"
                gate.save_champion(sign_bundle(bundle, gate.key))
                applied = desk.reload_champion()
                self.assertEqual(applied["vol_spike"], 1.6)
                self.assertEqual(desk.risk.config.vol_spike, 1.6)
                self.assertEqual(desk.risk.config.max_slip_bps, 25.0)
                self.assertEqual(desk.champion.current().regime.atr_spike, 1.6)
                level, detail = desk.feature_drift_status()
                self.assertEqual(level, "GREEN")
                self.assertIn("no_reference", detail)
            finally:
                quotes.set_history_sink(None)


if __name__ == "__main__":
    unittest.main()

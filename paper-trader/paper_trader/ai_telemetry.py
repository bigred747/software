"""Hash-chained AI decision audit log and drift (PSI) measurement.

PSI method
----------
Raw PSI on a 60-bar window of autocorrelated features routinely exceeds 0.25
even when nothing has changed. We calibrate it empirically:
  * 5 quantile bins fixed on the training data;
  * the latest 60 rows are compared with the training rows before them;
  * for each feature, the expected no-drift PSI is measured on the training
    data itself by holding out 60-row blocks and scoring each against the rest
    (this keeps the feature's own autocorrelation);
  * that baseline is subtracted (floored at 0);
  * the reported value is the median over monitored features, so most of them
    must shift together. Above 0.25 the model is advisory only.
"""

from __future__ import annotations

import bisect
import hashlib
import json
import math
import threading
from datetime import datetime, timezone
from pathlib import Path

from paper_trader.zones import zone

PSI_LIMIT = 0.25
PSI_BINS = 5
PSI_WINDOW = 60
PSI_MIN_REF = 120
_LOCK = threading.Lock()
_REFUSE_LOCK = threading.Lock()
_REFUSED: dict = {}
GENESIS = "0" * 64


def _digest(record: dict) -> str:
    body = {k: v for k, v in record.items() if k != "hash"}
    return hashlib.sha256(json.dumps(body, sort_keys=True, separators=(",", ":"), default=str).encode()).hexdigest()


class AuditLog:
    def __init__(self, path="logs/ai_decision_audit.jsonl"):
        self.path = Path(path)

    def _last(self) -> str:
        if not self.path.is_file():
            return GENESIS
        with self.path.open("rb") as fh:
            fh.seek(0, 2)
            size = fh.tell()
            span = 65536
            while True:
                fh.seek(max(0, size - span))
                lines = fh.read().splitlines()
                if not lines:
                    return GENESIS
                if len(lines) > 1 or span >= size:
                    return json.loads(lines[-1])["hash"]
                span *= 4

    def append(self, signal: dict, event: str = "decision", now: datetime | None = None) -> dict:
        now = now or datetime.now(timezone.utc)
        record = {
            "event": event,
            "timestamp_utc": now.astimezone(timezone.utc).isoformat(),
            "denver_date": now.astimezone(zone("America/Denver")).date().isoformat(),
            "symbol": signal.get("symbol"),
            "bar_date": signal.get("bar_date"),
            "status": signal.get("status"),
            "model_state": signal.get("model_state"),
            "feature_hash": signal.get("feature_hash"),
            "model_version": signal.get("model_version"),
            "outputs": {
                "hmm_regime": signal.get("hmm_regime"),
                "hmm_bull_prob": signal.get("hmm_bull_prob"),
                "gbm_win_prob": signal.get("gbm_win_prob"),
                "meta_pass": signal.get("meta_pass"),
                "meta_confidence": signal.get("meta_confidence"),
                "lstm_seq_score": signal.get("lstm_seq_score"),
                "ppo_size_multiplier": signal.get("ppo_size_multiplier"),
                "ppo_stop_atr_mult": signal.get("ppo_stop_atr_mult"),
                "ppo_target_atr_mult": signal.get("ppo_target_atr_mult"),
            },
            "gates": signal.get("gates") or {},
            "consensus": bool(signal.get("consensus")),
            "psi": signal.get("psi"),
            "latency_ms": signal.get("latency_ms"),
            "reason": signal.get("reason"),
        }
        for extra in ("side", "source"):
            if signal.get(extra):
                record[extra] = signal[extra]
        with _LOCK:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            record["prev_hash"] = self._last()
            record["hash"] = _digest(record)
            with self.path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(record, sort_keys=True, default=str) + "\n")
        return record

    def refuse(self, signal: dict, now: datetime | None = None) -> bool:
        """Log a refusal at most once per (symbol, Denver day, reason), across restarts."""
        now = now or datetime.now(timezone.utc)
        day = now.astimezone(zone("America/Denver")).date().isoformat()
        key = (str(signal.get("symbol")), str(signal.get("reason")))
        with _REFUSE_LOCK:
            slot = _REFUSED.get(str(self.path))
            if slot is None or slot[0] != day:
                seen = set()
                if self.path.is_file():
                    with self.path.open(encoding="utf-8", errors="replace") as fh:
                        for line in fh:
                            if '"order_refused"' in line and day in line:
                                try:
                                    rec = json.loads(line)
                                except ValueError:
                                    continue
                                if rec.get("event") == "order_refused" and rec.get("denver_date") == day:
                                    seen.add((str(rec.get("symbol")), str(rec.get("reason"))))
                slot = _REFUSED[str(self.path)] = (day, seen)
            if key in slot[1]:
                return False
            self.append(signal, "order_refused", now)
            slot[1].add(key)
            return True

    def verify(self) -> bool:
        prev = GENESIS
        if not self.path.is_file():
            return True
        try:
            for line in self.path.read_text(encoding="utf-8").splitlines():
                rec = json.loads(line)
                if rec.get("prev_hash") != prev or rec.get("hash") != _digest(rec):
                    return False
                prev = rec["hash"]
        except (ValueError, KeyError):
            return False
        return True


def log_decision(signal, path="logs/ai_decision_audit.jsonl", event="decision"):
    data = signal.to_dict() if hasattr(signal, "to_dict") else signal
    return AuditLog(path).append(data, event)


# ---------------------------------------------------------------- PSI

def _shares(values, cuts):
    counts = [0] * (len(cuts) + 1)
    for v in values:
        counts[bisect.bisect_left(cuts, v)] += 1
    n = len(values)
    return [max(c / n, 0.005) for c in counts]


def _cuts(values, bins=PSI_BINS):
    s = sorted(values)
    return sorted({s[int(len(s) * q / bins)] for q in range(1, bins)} - {s[-1]})


def psi(expected, actual, bins=PSI_BINS) -> float:
    """Plain population stability index on quantile bins of `expected`."""
    cuts = _cuts(expected, bins)
    return sum((a - e) * math.log(a / e) for e, a in zip(_shares(expected, cuts), _shares(actual, cuts)))


def _div(expected, actual):
    return sum((a - e) * math.log(a / e) for e, a in zip(expected, actual))


def _null(values):
    """Mean PSI of held-out blocks inside the reference sample."""
    w = min(PSI_WINDOW, len(values) // 3)
    span = len(values) - w
    scores = []
    for k in range(8):
        a = span * k // 7
        rest = values[:a] + values[a + w:]
        cuts = _cuts(rest)
        scores.append(_div(_shares(rest, cuts), _shares(values[a:a + w], cuts)))
    return sum(scores) / len(scores)


def psi_reference(columns: dict) -> dict:
    ref = {}
    for name, values in columns.items():
        if len(values) < PSI_MIN_REF:
            continue
        cuts = _cuts(values)
        if cuts:
            ref[name] = {"cuts": cuts, "shares": _shares(values, cuts), "null": _null(values)}
    return ref


def drift(ref: dict, columns: dict):
    """Excess median PSI over the in-sample baseline, or None without a reference."""
    scores = []
    for name, r in ref.items():
        values = columns.get(name) or []
        if len(values) >= PSI_WINDOW // 2:
            scores.append(max(0.0, _div(r["shares"], _shares(values, r["cuts"])) - r["null"]))
    if not scores:
        return None
    scores.sort()
    mid = len(scores) // 2
    return scores[mid] if len(scores) % 2 else (scores[mid - 1] + scores[mid]) / 2

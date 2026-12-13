"""The live champion as the desk reads it: verified parameters, with safe defaults when it cannot be trusted."""

from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from paper_trader.ml_pipeline import store
from paper_trader.ml_pipeline.drift import FeatureReference
from paper_trader.regime import DEFAULT_THRESHOLDS, RegimeThresholds

log = logging.getLogger("paper_trader.ml.live")

CHAMPION_FILE = "champion.json"


@dataclass(frozen=True)
class LiveParameters:
    regime: RegimeThresholds = DEFAULT_THRESHOLDS
    vol_spike: float = 2.0
    max_slip_bps: float = 50.0
    version: str = "default"
    source: str = "default"
    entry_probability: float | None = None
    reasons: tuple[str, ...] = field(default_factory=tuple)

    def to_dict(self) -> dict[str, Any]:
        return {
            "regime": self.regime.to_dict(),
            "vol_spike": self.vol_spike,
            "max_slip_bps": self.max_slip_bps,
            "version": self.version,
            "source": self.source,
            "entry_probability": self.entry_probability,
            "reasons": list(self.reasons),
        }


class LiveChampion:
    """Reads ``champion.json`` and re-reads it when the file changes, and at least every ``ttl`` seconds
    so a swap that leaves the file's size and timestamp alone is still caught.

    Any failure (no file, bad HMAC, malformed content) yields the defaults, so a damaged model can
    never loosen a control.
    """

    def __init__(self, models_dir: Path, ttl: float = 30.0) -> None:
        self.models_dir = Path(models_dir)
        self.ttl = ttl
        self._read_at = float("-inf")
        self.path = self.models_dir / CHAMPION_FILE
        self._lock = threading.Lock()
        self._stamp: tuple[int, int, int] | None = None
        self._params = LiveParameters()
        self._reference: FeatureReference | None = None

    def _fingerprint(self) -> tuple[int, int, int] | None:
        try:
            info = self.path.stat()
        except OSError:
            return None
        return (info.st_mtime_ns, info.st_size, info.st_ino)

    def refresh(self) -> LiveParameters:
        with self._lock:
            stamp = self._fingerprint()
            now = time.monotonic()
            if stamp == self._stamp and now - self._read_at < self.ttl:
                return self._params
            self._stamp = stamp
            self._read_at = now
            self._reference = None
            if stamp is None:
                self._params = LiveParameters(reasons=("no_champion",))
                return self._params
            try:
                from paper_trader.ml_pipeline.pipeline import read_bundle

                key = store.load_key(self.models_dir, create=False)
                bundle = read_bundle(self.path, key)
            except (store.ModelIntegrityError, OSError) as exc:
                log.error("champion refused, using defaults: %s", exc)
                self._params = LiveParameters(reasons=(f"refused:{exc}",))
                return self._params
            try:
                self._reference = bundle.reference()
            except (KeyError, TypeError, ValueError):
                self._reference = None
            self._params = LiveParameters(
                regime=RegimeThresholds.from_mapping(bundle.regime_thresholds),
                vol_spike=float(bundle.risk.get("vol_spike", 2.0)),
                max_slip_bps=float(bundle.risk.get("max_slip_bps", 50.0)),
                version=bundle.version,
                source=bundle.source,
                entry_probability=bundle.entry_probability,
            )
            return self._params

    def current(self) -> LiveParameters:
        return self.refresh()

    def reference(self) -> FeatureReference | None:
        self.refresh()
        return self._reference

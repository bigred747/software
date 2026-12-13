"""A small logistic model for "does the next hold window go up", written without third-party packages.

It is deterministic: fixed start, fixed iteration count, no random draws. Inputs are already
standardized by a scaler fitted on the training fold.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Mapping, Sequence

from paper_trader.ml_pipeline.calibration import Calibrator, calibrator_from_dict, sigmoid
from paper_trader.ml_pipeline.features import RegimeEncoder, Scaler


@dataclass
class LogisticModel:
    names: tuple[str, ...]
    weights: list[float] = field(default_factory=list)
    bias: float = 0.0

    def fit(
        self,
        matrix: Sequence[Sequence[float]],
        labels: Sequence[int],
        *,
        l2: float = 0.05,
        rate: float = 0.3,
        iterations: int = 400,
    ) -> "LogisticModel":
        if not matrix or len(matrix) != len(labels):
            raise ValueError("model needs matching, non-empty rows and labels")
        width = len(self.names)
        count = float(len(matrix))
        weights = [0.0] * width
        bias = 0.0
        for _ in range(iterations):
            grad = [0.0] * width
            grad_bias = 0.0
            for row, label in zip(matrix, labels):
                err = sigmoid(sum(w * x for w, x in zip(weights, row)) + bias) - label
                grad_bias += err
                for column in range(width):
                    grad[column] += err * row[column]
            for column in range(width):
                weights[column] -= rate * (grad[column] / count + l2 * weights[column])
            bias -= rate * grad_bias / count
        self.weights, self.bias = weights, bias
        return self

    def score(self, row: Sequence[float]) -> float:
        """Raw log-odds. Calibration maps this to a probability."""
        return sum(w * x for w, x in zip(self.weights, row)) + self.bias

    def to_dict(self) -> dict[str, Any]:
        return {"names": list(self.names), "weights": list(self.weights), "bias": self.bias}

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any]) -> "LogisticModel":
        names = tuple(str(name) for name in raw.get("names") or ())
        weights = [float(value) for value in raw.get("weights") or []]
        if not names or len(weights) != len(names):
            raise ValueError("model weights do not match its feature names")
        return cls(names, weights, float(raw.get("bias") or 0.0))


@dataclass
class SignalModel:
    """Everything needed to score a new bar: scaler, encoder, weights, calibration."""

    scaler: Scaler
    encoder: RegimeEncoder
    model: LogisticModel
    calibrator: Calibrator | None
    horizon: int

    def probability(self, values: Sequence[float], regime: str) -> float:
        scaled = self.scaler.transform([values])[0]
        hot = self.encoder.transform([regime])[0]
        raw = self.model.score(scaled + hot)
        return self.calibrator.predict(raw) if self.calibrator else sigmoid(raw)

    def to_dict(self) -> dict[str, Any]:
        return {
            "scaler": self.scaler.to_dict(),
            "encoder": self.encoder.to_dict(),
            "model": self.model.to_dict(),
            "calibrator": self.calibrator.to_dict() if self.calibrator else None,
            "horizon": self.horizon,
        }

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any]) -> "SignalModel":
        return cls(
            Scaler.from_dict(raw["scaler"]),
            RegimeEncoder.from_dict(raw["encoder"]),
            LogisticModel.from_dict(raw["model"]),
            calibrator_from_dict(raw.get("calibrator")),
            int(raw.get("horizon") or 5),
        )

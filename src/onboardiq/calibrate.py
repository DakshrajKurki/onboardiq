"""Turn raw match scores into honest probabilities, then route decisions.

A logistic model over a handful of features is fitted on a *separate* dev split of the benchmark
(never the test split). The auto-accept threshold is the lowest probability at which dev precision
stays >= the target (default 98%). Everything above it is applied automatically but stays visible.
"""
from __future__ import annotations

import json
import math
from importlib import resources
from pathlib import Path

import numpy as np

FEATURES = ["score", "margin", "lexical", "value", "is_none", "from_memory", "llm_agree"]


def featurize(score: float, margin: float, lexical: float, value: float, is_none: bool,
              from_memory: bool = False, llm_agree: float = 0.0) -> list[float]:
    return [score, margin, lexical, value, float(is_none), float(from_memory), llm_agree]


class Calibrator:
    def __init__(self, coef: list[float] | None = None, intercept: float = 0.0,
                 t_auto: float = 0.9, t_review: float = 0.5, meta: dict | None = None):
        self.coef = coef
        self.intercept = intercept
        self.t_auto = t_auto
        self.t_review = t_review
        self.meta = meta or {}

    # ---------------------------------------------------------------- inference
    def probability(self, x: list[float]) -> float:
        if self.coef is None:  # untrained fallback: a hand-set sigmoid
            score, margin, lexical, value, is_none, mem, _ = x
            if mem:
                return 0.99
            z = 9 * (0.5 - score) if is_none else 8 * (score - 0.55) + 5 * margin
            return 1 / (1 + math.exp(-z))
        z = self.intercept + float(np.dot(self.coef, x))
        return 1 / (1 + math.exp(-z))

    def route(self, p: float) -> str:
        if p >= self.t_auto:
            return "auto"
        if p >= self.t_review:
            return "review"
        return "manual"

    # ---------------------------------------------------------------- training
    @classmethod
    def fit(cls, X: list[list[float]], y: list[int], target_precision: float = 0.98) -> "Calibrator":
        from sklearn.linear_model import LogisticRegression

        Xa, ya = np.asarray(X), np.asarray(y)
        model = LogisticRegression(C=1.0, max_iter=2000).fit(Xa, ya)
        cal = cls(model.coef_[0].tolist(), float(model.intercept_[0]))
        probs = np.array([cal.probability(x) for x in X])
        cal.t_auto = pick_threshold(probs, ya, target_precision)
        cal.meta = {"n_train": len(y), "train_accuracy": float(ya.mean()), "ece_train": ece(probs, ya),
                    "target_precision": target_precision}
        return cal

    def save(self, path: str | Path) -> None:
        Path(path).write_text(json.dumps({"features": FEATURES, "coef": self.coef, "intercept": self.intercept,
                                          "t_auto": self.t_auto, "t_review": self.t_review, "meta": self.meta}, indent=2))

    @classmethod
    def load(cls, path: str | Path | None = None) -> "Calibrator":
        try:
            text = Path(path).read_text() if path else (resources.files("onboardiq") / "data" / "calibration.json").read_text()
        except (FileNotFoundError, OSError):
            return cls()
        d = json.loads(text)
        return cls(d["coef"], d["intercept"], d["t_auto"], d.get("t_review", 0.5), d.get("meta"))


def pick_threshold(probs: np.ndarray, y: np.ndarray, target_precision: float) -> float:
    """Smallest threshold whose precision on decisions >= threshold meets the target."""
    order = np.argsort(-probs)
    best = 0.999
    correct = 0
    for k, idx in enumerate(order, start=1):
        correct += y[idx]
        if correct / k >= target_precision:
            best = float(probs[idx])
    return round(min(max(best, 0.5), 0.999), 4)


def ece(probs, y, bins: int = 10) -> float:
    """Expected calibration error."""
    probs, y = np.asarray(probs, dtype=float), np.asarray(y, dtype=float)
    total = 0.0
    for b in range(bins):
        lo, hi = b / bins, (b + 1) / bins
        mask = (probs > lo) & (probs <= hi) if b else (probs >= lo) & (probs <= hi)
        if mask.any():
            total += mask.mean() * abs(probs[mask].mean() - y[mask].mean())
    return round(float(total), 4)

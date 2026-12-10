"""Column profiling: the evidence the mapper reasons over."""
from __future__ import annotations

from dataclasses import dataclass, field

from .validators import VALIDATORS, is_sequence, pass_rate

PROFILE_VALIDATORS = ["gstin", "pan", "pincode", "phone_in", "email", "hs_code", "date", "amount", "number", "number_unit", "money", "in_state", "in_city"]


@dataclass
class ColumnProfile:
    name: str
    index: int
    n: int
    null_rate: float
    distinct_ratio: float
    samples: list[str]
    patterns: dict[str, float] = field(default_factory=dict)
    inferred_type: str = "string"
    avg_len: float = 0.0

    def serialize(self, mask: bool = False) -> str:
        pats = ", ".join(f"{k} {v:.0%}" for k, v in sorted(self.patterns.items(), key=lambda kv: -kv[1]) if v >= 0.5)
        samples = self.samples[:5]
        if mask:
            from .privacy import mask_samples

            samples = mask_samples(self.name, samples, self.patterns)
        return (f"{self.name} | type: {self.inferred_type} | patterns: {pats or 'none'} | "
                f"samples: {', '.join(samples)}")


def _infer_type(p: dict[str, float]) -> str:
    order = ["gstin", "pan", "email", "phone_in", "date", "number_unit", "number", "amount"]
    for k in order:
        if p.get(k, 0) >= 0.8:
            return {"phone_in": "phone", "number_unit": "quantity_with_unit"}.get(k, k)
    return "string"


def profile_column(name: str, index: int, values: list[str | None], sample_size: int = 400) -> ColumnProfile:
    n = len(values)
    present = [v for v in values if v not in (None, "")]
    sample = present[:sample_size]
    distinct = list(dict.fromkeys(present))
    patterns = {k: pass_rate(sample, k) for k in PROFILE_VALIDATORS} if sample else {}
    if sample:
        patterns["sequence"] = 1.0 if is_sequence(sample[:200]) else 0.0
    # a column of plain integers is "number", don't also call it an HS code / pincode unless lengths fit
    return ColumnProfile(
        name=name,
        index=index,
        n=n,
        null_rate=1 - len(present) / n if n else 1.0,
        distinct_ratio=len(distinct) / len(present) if present else 0.0,
        samples=[str(v) for v in distinct[:8]],
        patterns=patterns,
        inferred_type=_infer_type(patterns),
        avg_len=sum(len(str(v)) for v in sample) / len(sample) if sample else 0.0,
    )


def profile_table(table) -> list[ColumnProfile]:
    return [profile_column(h, j, table.column(j)) for j, h in enumerate(table.header)]


def quality_score(profiles: list[ColumnProfile]) -> float:
    """Rough 0-100 data-quality score: completeness and type consistency."""
    if not profiles:
        return 0.0
    parts = []
    for p in profiles:
        consistency = max(p.patterns.values(), default=0.0) if p.inferred_type != "string" else 1.0
        parts.append(0.6 * (1 - p.null_rate) + 0.4 * consistency)
    return round(100 * sum(parts) / len(parts), 1)

"""PII masking: sample values are masked before anything is sent to an external LLM."""
from __future__ import annotations

import re

from .validators import VALIDATORS

_EMAIL = re.compile(r"^([^@\s])[^@\s]*(@.+)$")


def mask_value(value: str, kind: str | None = None) -> str:
    s = str(value)
    kind = kind or detect_kind(s)
    if kind == "email":
        return _EMAIL.sub(r"\1***\2", s)
    if kind == "phone_in":
        digits = re.sub(r"\D", "", s)
        return "+91 " + "X" * 8 + digits[-2:]
    if kind in ("gstin", "pan"):
        return s[:2] + "X" * (len(s) - 4) + s[-2:]
    if kind == "person":
        return " ".join(w[0] + "." for w in s.split() if w)
    return s


def detect_kind(s: str) -> str | None:
    for k in ("email", "gstin", "pan", "phone_in"):
        if VALIDATORS[k](s):
            return k
    return None


PERSON_HINTS = re.compile(r"\b(name|contact|person|first|last|surname|owner|salesperson)\b", re.I)


def mask_samples(header: str, samples: list[str], patterns: dict[str, float]) -> list[str]:
    """Mask a column's samples. Person-name columns are reduced to initials."""
    kind = None
    for k in ("email", "gstin", "pan", "phone_in"):
        if patterns.get(k, 0) >= 0.5:
            kind = k
            break
    company_like = re.search(r"company|firm|org|business|buyer|consignee|party|customer|importer", header, re.I)
    if kind is None and PERSON_HINTS.search(header) and not company_like:
        kind = "person"
    return [mask_value(s, kind) if kind else s for s in samples]

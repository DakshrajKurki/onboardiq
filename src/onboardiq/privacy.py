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


NAME_COLUMN = re.compile(r"name|contact|person|first|last|surname|owner|salesperson|customer|buyer|consignee|"
                         r"party|client|importer|recipient|bill\s*to|ship\s*to|grahak|kharidar", re.I)
# A value with one of these words is a business, and business names are not personal data.
COMPANY_WORD = re.compile(
    r"\b(ltd|limited|pvt|private|llp|llc|inc|corp|corporation|co|company|gmbh|srl|spa|sa|bv|fze|fzco|wll|pty|plc|"
    r"trading|traders|trade|exports?|imports?|industries|enterprises?|international|global|group|stores?|shop|"
    r"boutique|mart|works|house|sons|brothers|bros|agency|agencies|solutions|services|marble|granite|stones?|"
    r"tiles|textiles?|fashions?|retail|wholesale|distributors?|suppliers?|marketing)\b\.?", re.I)


def mask_samples(header: str, samples: list[str], patterns: dict[str, float]) -> list[str]:
    """Mask a column's samples before they leave the machine.

    Emails, phones, GSTIN and PAN are masked wherever they appear. In any column that could hold names
    (customer, buyer, party, contact...), each value that does not look like a business is cut to
    initials: real customer lists mix shops ("Mangalam Shop") with individuals ("R. L.").
    """
    for k in ("email", "gstin", "pan", "phone_in"):
        if patterns.get(k, 0) >= 0.5:
            return [mask_value(s, k) for s in samples]
    if not NAME_COLUMN.search(header):
        return list(samples)
    out = []
    for s in samples:
        text = str(s)
        if COMPANY_WORD.search(text) or not re.search(r"[A-Za-z\u0900-\u097F]", text):
            out.append(text)
        else:
            out.append(mask_value(text, "person"))
    return out

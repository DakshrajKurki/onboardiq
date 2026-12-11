"""Candidate retrieval: three cheap, explainable signals per (source column, target field).

  lexical   fuzzy match of the normalised header against the field name + synonyms
  semantic  embedding similarity (sentence-transformers if installed, else char n-gram TF-IDF)
  value     how well the column's *values* fit the field (GSTIN checksum rate, date parse rate, ...)
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass

import numpy as np
from rapidfuzz import fuzz

from .profile import ColumnProfile
from .schema import TargetField, TargetSchema

ABBREVIATIONS = {
    "qty": "quantity", "qnty": "quantity", "amt": "amount", "inv": "invoice", "invc": "invoice",
    "no": "number", "num": "number", "nbr": "number", "dt": "date", "desc": "description",
    "descr": "description", "cust": "customer", "pos": "place of supply", "hsn": "hs code",
    "mob": "mobile", "ph": "phone", "tel": "phone", "addr": "address", "val": "value",
    "cty": "country", "ctry": "country", "dest": "destination", "pol": "port of loading",
    "sb": "shipping bill", "uom": "unit", "fname": "first name", "lname": "last name",
    "org": "organization", "desig": "designation", "rev": "revenue", "nm": "name", "ttl": "total",
    "txbl": "taxable", "co": "company", "comp": "company", "fob": "fob", "id": "id",
    "gstn": "gstin", "gst": "gst", "pin": "pin", "eml": "email", "mail": "email", "yr": "year",
    "pcs": "pieces", "wt": "weight", "prod": "product", "itm": "item", "bal": "balance", "ref": "reference", "srl": "serial", "sr": "serial",
}
HINGLISH = {
    "naam": "name", "tarikh": "date", "tithi": "date", "dinank": "date", "rakam": "amount",
    "rashi": "amount", "matra": "quantity", "maal": "goods", "grahak": "customer",
    "kharidar": "buyer", "desh": "country", "bandargah": "port", "kul": "total", "mulya": "value",
    "keemat": "price", "sheher": "city", "shahar": "city", "rajya": "state", "patta": "address",
    "sankhya": "number", "kram": "serial", "vivran": "description", "vastu": "item",
}
_UNIT_HINT = re.compile(r"[\(\[]\s*(mt|kg|kgs|sqm|sqft|sq\.?\s?ft|sq\.?\s?m|pcs|cbm|inr|rs|₹|%)\s*[\)\]]", re.I)


def normalize_header(h: str) -> str:
    s = re.sub(r"([a-z])([A-Z])", r"\1 \2", str(h))
    s = _UNIT_HINT.sub(" ", s)
    s = s.lower().replace("₹", " ")
    s = re.sub(r"[_\-./#:()\[\]]+", " ", s)
    s = re.sub(r"[^a-z0-9ऀ-ॿ ]+", " ", s)
    tokens = [ABBREVIATIONS.get(t, HINGLISH.get(t, t)) for t in s.split()]
    return " ".join(tokens).strip()


def unit_hint(h: str) -> str | None:
    m = _UNIT_HINT.search(str(h))
    if not m:
        return None
    u = re.sub(r"[\s.]", "", m.group(1).lower())
    return {"mt": "MT", "kg": "KG", "kgs": "KG", "sqm": "SQM", "sqft": "SQFT", "pcs": "PCS", "cbm": "CBM"}.get(u)


def lexical_score(src_norm: str, field: TargetField) -> float:
    best = 0.0
    for cand in [field.label, *field.synonyms]:
        c = normalize_header(cand)
        if not c or not src_norm:
            continue
        if c == src_norm:
            return 1.0
        s = max(fuzz.ratio(src_norm, c), fuzz.token_sort_ratio(src_norm, c)) / 100
        # partial credit when one side contains the other as whole words ("invoice" vs "invoice number")
        a, b = set(src_norm.split()), set(c.split())
        if a and b and (a <= b or b <= a):
            s = max(s, 0.55 + 0.4 * len(a & b) / len(a | b))
        best = max(best, s)
    return best


class Embedder:
    """sentence-transformers (bge-small) when available, else char n-gram TF-IDF."""

    def __init__(self, backend: str | None = None):
        self.backend = backend or os.environ.get("ONBOARDIQ_EMBEDDER", "auto")
        self._model = None
        if self.backend in ("auto", "st"):
            try:
                from sentence_transformers import SentenceTransformer

                self._model = SentenceTransformer(os.environ.get("ONBOARDIQ_EMBED_MODEL", "BAAI/bge-small-en-v1.5"))
                self.backend = "st"
            except Exception:
                self.backend = "tfidf"

    def similarity(self, left: list[str], right: list[str]) -> np.ndarray:
        if self.backend == "st" and self._model is not None:
            a = self._model.encode(left, normalize_embeddings=True)
            b = self._model.encode(right, normalize_embeddings=True)
            return np.clip(a @ b.T, 0, 1)
        from sklearn.feature_extraction.text import TfidfVectorizer

        vec = TfidfVectorizer(analyzer="char_wb", ngram_range=(2, 4), sublinear_tf=True)
        m = vec.fit_transform(left + right)
        a, b = m[: len(left)], m[len(left):]
        return np.asarray((a @ b.T).todense())


# How much a passing value test proves. A GSTIN checksum is near-proof; "is a number" proves little.
VALIDATOR_STRENGTH = {"gstin": 1.0, "pan": 1.0, "email": 1.0, "phone_in": 0.9, "in_state": 0.9, "in_city": 0.8,
                      "pincode": 0.6, "hs_code": 0.5, "date": 0.7, "amount": 0.3, "number": 0.3}


def value_affinity(profile: ColumnProfile, field: TargetField) -> float:
    p = profile.patterns
    if p.get("sequence", 0) >= 1.0:  # a 1..n row counter is never a business field
        return 0.05
    v = field.value_validator()
    if field.type == "enum" and field.allowed:
        hits = 0
        for s in profile.samples:
            best = max(fuzz.ratio(str(s).upper(), a) for a in field.allowed)
            hits += best >= 80
        return hits / len(profile.samples) if profile.samples else 0.0
    if v == "number":
        return max(p.get("number", 0), p.get("number_unit", 0))
    if v == "amount":
        # amounts are numbers too; penalise columns that are clearly IDs/dates
        return p.get("amount", 0) * (1 - 0.7 * max(p.get("date", 0), p.get("phone_in", 0), p.get("pincode", 0)))
    if v:
        return p.get(v, 0.0)
    # plain text field: penalise strongly-typed columns (a date column is not a buyer name)
    typed = max(p.get(k, 0) for k in ("date", "email", "gstin", "pan", "money", "number_unit"))
    score = 1 - 0.85 * typed
    filled = profile.n * (1 - profile.null_rate)
    if field.type == "string" and filled >= 100 and profile.distinct_ratio * filled <= 2.5:
        score *= 0.3  # two values over hundreds of rows is a flag ("Merchant"/"Amazon"), not a name or an ID
    return score


def _norm_value(v: str) -> str:
    return re.sub(r"\s+", " ", str(v).strip().lower())


def value_overlap(profile_values: list[str], examples: list[str]) -> float:
    """Share of a column's distinct values that also occur in the target's example values."""
    a = {_norm_value(v) for v in profile_values if v not in (None, "")}
    b = {_norm_value(v) for v in examples if v not in (None, "")}
    if not a or not b:
        return 0.0
    return len(a & b) / min(len(a), len(b))


@dataclass
class ScoreMatrix:
    sources: list[str]
    targets: list[str]
    lexical: np.ndarray
    semantic: np.ndarray
    value: np.ndarray
    combined: np.ndarray


WEIGHTS = {
    "lexical": (1.0, 0.0, 0.0),
    "lexical+semantic": (0.65, 0.35, 0.0),
    "full": (0.45, 0.20, 0.35),
}


def score_matrix(profiles: list[ColumnProfile], schema: TargetSchema, embedder: Embedder | None = None,
                 signals: str = "full", distinct_values: list[list[str]] | None = None) -> ScoreMatrix:
    n, m = len(profiles), len(schema.fields)
    lex = np.zeros((n, m))
    val = np.zeros((n, m))
    norms = [normalize_header(p.name) for p in profiles]
    for i, p in enumerate(profiles):
        for j, f in enumerate(schema.fields):
            lex[i, j] = lexical_score(norms[i], f)
            val[i, j] = value_affinity(p, f)
    wl, ws, wv = WEIGHTS[signals]
    if ws > 0:
        embedder = embedder or Embedder("tfidf")
        if embedder.backend == "st":
            left = [p.serialize() for p in profiles]
            right = [f.serialize() for f in schema.fields]
            sem = embedder.similarity(left, right)
        else:
            right_variants = [[normalize_header(x) for x in [f.label, *f.synonyms]] for f in schema.fields]
            flat = [x for vs in right_variants for x in vs]
            sim = embedder.similarity(norms, flat)
            sem = np.zeros((n, m))
            k = 0
            for j, vs in enumerate(right_variants):
                sem[:, j] = sim[:, k : k + len(vs)].max(axis=1)
                k += len(vs)
    else:
        sem = np.zeros((n, m))
    if wv > 0:
        # Fields with a real value test (GSTIN, date, amount...) treat the pass-rate as positive evidence.
        # Plain-text fields only use it as a veto: every column "is text", so it proves nothing.
        strength = np.array([0.8 if f.type == "enum" else VALIDATOR_STRENGTH.get(f.value_validator() or "", 0.0)
                             for f in schema.fields])
        if any(f.examples for f in schema.fields):
            # Target columns with known example values: overlap of actual values is strong evidence.
            vals = distinct_values or [p.samples for p in profiles]
            for j, f in enumerate(schema.fields):
                if f.examples and not f.value_validator():
                    for i in range(n):
                        val[i, j] = max(val[i, j] * 0.25, value_overlap(vals[i], f.examples))
                    strength[j] = 0.8
        has_test = (strength > 0).astype(float)
        evidence = (wl * lex + ws * sem + wv * strength * val) / (wl + ws + wv * strength)
        has_examples = np.array([1.0 if f.examples and not f.value_validator() else 0.0 for f in schema.fields])
        veto = np.where(has_examples > 0, 1.0, np.where(has_test > 0, 0.55 + 0.45 * val, 0.25 + 0.75 * val))
        combined = evidence * veto
        # Some fields cannot be told apart by values (CGST vs IGST vs any amount): without header evidence, hold back.
        gate = np.array([1.0 if not f.needs_header else 0.0 for f in schema.fields])
        if gate.min() < 1:
            header = np.clip((np.maximum(lex, sem) - 0.5) / 0.3, 0, 1)  # only a strong header match counts
            combined = np.where(gate > 0, combined, combined * (0.35 + 0.65 * header))
    else:
        combined = wl * lex + ws * sem
    return ScoreMatrix([p.name for p in profiles], schema.names, lex, sem, val, combined)

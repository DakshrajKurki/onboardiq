"""A small, typed transform DSL. The agent proposes ops; nothing ever exec()s generated code.

Every op is a plain dict like {"op": "parse_date", "order": "DMY"}, so it can be shown on a fix card,
stored in an audit log, replayed, and undone.
"""
from __future__ import annotations

import re
from datetime import date
from typing import Any, Callable

from rapidfuzz import fuzz, process

from .schema import TargetField
from .validators import (
    UNIT_ALIASES,
    detect_date_order,
    normalize_phone_in,
    parse_amount,
    parse_date,
    parse_number,
    split_number_unit,
)
from .validators.india import clean_id

Op = dict[str, Any]


def _strip(v, **_):
    return None if v is None else (str(v).strip() or None)


def _upper_id(v, **_):
    return None if v is None else clean_id(v) or None


def _lower(v, **_):
    return None if v is None else str(v).strip().lower() or None


def _digits(v, **_):
    if v is None:
        return None
    s = re.sub(r"\D", "", str(v).removesuffix(".0"))
    return s or None


def _map_enum(v, allowed: list[str] | None = None, **_):
    if v is None:
        return None
    s = str(v).strip()
    alias = UNIT_ALIASES.get(s.lower().rstrip("."))
    if allowed and alias in allowed:
        return alias
    if not allowed:
        return s
    hit = process.extractOne(s.upper(), allowed, scorer=fuzz.ratio)
    return hit[0] if hit and hit[1] >= 70 else None


def _split_unit(v, part: str = "value", **_):
    su = split_number_unit(v) if v is not None else None
    if su:
        return su[0] if part == "value" else su[1]
    return parse_number(v) if part == "value" else None


def _split_name(v, part: str = "first", **_):
    if v is None:
        return None
    s = re.sub(r"^(mr|mrs|ms|dr|shri|smt)\.?\s+", "", str(v).strip(), flags=re.I)
    if "," in s:  # "Sharma, Priya"
        last, first = [x.strip() for x in s.split(",", 1)]
    else:
        bits = s.split()
        first, last = (bits[0], " ".join(bits[1:])) if bits else (None, None)
    return (first or None) if part == "first" else (last or None)


OPS: dict[str, Callable[..., Any]] = {
    "strip": _strip,
    "upper_id": _upper_id,
    "lower": _lower,
    "digits": _digits,
    "parse_date": lambda v, order="DMY", **_: parse_date(v, order, allow_serial=True),
    "parse_amount": lambda v, **_: parse_amount(v),
    "parse_number": lambda v, **_: parse_number(v),
    "normalize_phone": lambda v, **_: normalize_phone_in(v) if v is not None else None,
    "map_enum": _map_enum,
    "split_number_unit": _split_unit,
    "split_name": _split_name,
    "constant": lambda v, value=None, **_: value,
}

OP_LABELS = {
    "parse_date": "Parse dates ({order})",
    "parse_amount": "Parse rupee amounts (₹, lakh/crore, commas)",
    "parse_number": "Parse numbers",
    "normalize_phone": "Normalise phone numbers to +91 format",
    "map_enum": "Map values to allowed list",
    "upper_id": "Clean ID (upper-case, remove spaces/dashes)",
    "split_number_unit": "Split '25 MT' into number and unit",
    "split_name": "Split full name",
    "digits": "Keep digits only",
    "lower": "Lower-case",
    "constant": "Fill constant '{value}'",
}


def default_plan(f: TargetField, values: list[str | None]) -> Op:
    if f.validator in ("gstin", "pan"):
        return {"op": "upper_id"}
    if f.validator in ("pincode",):
        return {"op": "digits"}
    if f.validator == "hs_code":
        return {"op": "digits"}
    return {
        "date": lambda: {"op": "parse_date", "order": detect_date_order([v for v in values if v][:500])},
        "amount": lambda: {"op": "parse_amount"},
        "number": lambda: {"op": "parse_number"},
        "integer": lambda: {"op": "parse_number"},
        "phone": lambda: {"op": "normalize_phone"},
        "email": lambda: {"op": "lower"},
        "enum": lambda: {"op": "map_enum", "allowed": f.allowed},
    }.get(f.type, lambda: {"op": "strip"})()


def apply_op(op: Op, values: list) -> list:
    fn = OPS[op["op"]]
    args = {k: v for k, v in op.items() if k != "op"}
    return [fn(v, **args) for v in values]


def describe(op: Op) -> str:
    label = OP_LABELS.get(op["op"], op["op"])
    try:
        return label.format(**op)
    except (KeyError, IndexError):
        return label


def to_display(v) -> str:
    if v is None:
        return "∅"
    if isinstance(v, date):
        return v.isoformat()
    if isinstance(v, float):
        return f"{v:,.2f}" if not v.is_integer() else f"{int(v):,}"
    return str(v)

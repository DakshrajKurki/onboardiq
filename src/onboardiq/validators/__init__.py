"""Value validators and parsers. Each validator answers: does this cell look like X?"""
from __future__ import annotations

import re
from datetime import date, datetime, timedelta
from typing import Callable

from .india import (
    format_inr,
    is_indian_city,
    is_indian_state,
    gstin_check_char,
    gstin_problem,
    is_gstin,
    is_gstin_format,
    is_pan,
    is_phone_in,
    is_pincode,
    normalize_phone_in,
    parse_amount,
)

__all__ = [
    "VALIDATORS", "pass_rate", "parse_date", "detect_date_order", "parse_number", "split_number_unit",
    "format_inr", "gstin_check_char", "gstin_problem", "is_gstin", "is_pan", "is_pincode",
    "normalize_phone_in", "parse_amount",
]

_EMAIL = re.compile(r"^[\w.+-]+@[\w-]+(\.[\w-]+)+$")
_HS = re.compile(r"^\d{4}(\.?\d{2}){0,3}$")
_MONEY_HINT = re.compile(r"[.,₹]|lakh|lac|\bcr\b|rs|inr|/-", re.I)
_MONTHS = {m: i for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], start=1)}
_MONTHS.update({"sept": 9, "june": 6, "july": 7})

_D_NUMERIC = re.compile(r"^(\d{1,4})[/\-.](\d{1,2})[/\-.](\d{1,4})$")
_D_TEXT = re.compile(r"^(\d{1,2})[\s\-/.]*([A-Za-z]{3,9})[\s\-/.,]*(\d{2,4})$")
_D_TEXT_US = re.compile(r"^([A-Za-z]{3,9})[\s\-/.]*(\d{1,2}),?[\s\-/.]*(\d{2,4})$")
_UNIT = re.compile(r"^\s*([+-]?[\d,]*\.?\d+)\s*([A-Za-z.]+)\s*$")
UNIT_ALIASES = {
    "mt": "MT", "ton": "MT", "tons": "MT", "tonne": "MT", "tonnes": "MT", "t": "MT",
    "sqm": "SQM", "sq.m": "SQM", "m2": "SQM", "sqmt": "SQM",
    "sqft": "SQFT", "sq.ft": "SQFT", "sft": "SQFT", "ft2": "SQFT",
    "kg": "KG", "kgs": "KG", "pcs": "PCS", "pc": "PCS", "nos": "PCS", "no": "PCS",
    "cbm": "CBM", "m3": "CBM",
}


def _month(token: str) -> int | None:
    t = token.lower().rstrip(".")
    if t in _MONTHS:
        return _MONTHS[t]
    full = ["january", "february", "march", "april", "may", "june", "july", "august",
            "september", "october", "november", "december"]
    if t in full:
        return full.index(t) + 1
    return _MONTHS.get(t[:3]) if len(t) == 3 else None


def _year(y: int) -> int:
    return y + 2000 if y < 70 else (y + 1900 if y < 100 else y)


def parse_date(value, order: str = "DMY", allow_serial: bool = False) -> date | None:
    """Parse a date string. `order` breaks ambiguity for numeric dates (Indian default: DMY)."""
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    s = str(value).strip()
    if not s:
        return None
    s = re.sub(r"[ T]\d{1,2}:\d{2}(:\d{2}(\.\d+)?)?\s*([AaPp][Mm])?$", "", s)  # drop a time part: "2010-12-01 08:26:00"
    try:
        if re.fullmatch(r"\d{5}(\.0)?", s):  # Excel serial number
            if not allow_serial:
                return None
            n = int(float(s))
            if 20000 < n < 60000:
                return date(1899, 12, 30) + timedelta(days=n)
            return None
        m = _D_NUMERIC.match(s)
        if m:
            a, b, c = (int(x) for x in m.groups())
            if len(m.group(1)) == 4:  # ISO yyyy-mm-dd
                return date(a, b, c)
            y = _year(c)
            d, mo = (a, b) if order == "DMY" else (b, a)
            if mo > 12 and d <= 12:  # obviously swapped
                d, mo = mo, d
            return date(y, mo, d)
        m = _D_TEXT.match(s)
        if m and _month(m.group(2)):
            return date(_year(int(m.group(3))), _month(m.group(2)), int(m.group(1)))
        m = _D_TEXT_US.match(s)
        if m and _month(m.group(1)):
            return date(_year(int(m.group(3))), _month(m.group(1)), int(m.group(2)))
    except ValueError:
        return None
    return None


def detect_date_order(values: list[str]) -> str:
    """Decide DMY vs MDY for a column of numeric dates by looking for components > 12."""
    dmy = mdy = 0
    for v in values:
        m = _D_NUMERIC.match(str(v).strip())
        if not m or len(m.group(1)) == 4:
            continue
        a, b = int(m.group(1)), int(m.group(2))
        if a > 12 >= b:
            dmy += 1
        elif b > 12 >= a:
            mdy += 1
    return "MDY" if mdy > dmy else "DMY"


def parse_number(value) -> float | None:
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    s = str(value).strip().replace(",", "")
    s = s.rstrip("%").strip()
    try:
        return float(s)
    except ValueError:
        su = split_number_unit(value)
        return su[0] if su else None


def split_number_unit(value) -> tuple[float, str] | None:
    """'25.5 MT' -> (25.5, 'MT'); returns None when there is no recognisable unit."""
    m = _UNIT.match(str(value))
    if not m:
        return None
    unit = UNIT_ALIASES.get(m.group(2).lower().rstrip("."))
    if not unit:
        return None
    return float(m.group(1).replace(",", "")), unit


def _is_number(v: str) -> bool:
    return parse_number(v) is not None and not re.search(r"[A-Za-z]", str(v))


VALIDATORS: dict[str, Callable[[str], bool]] = {
    "gstin": is_gstin_format,
    "gstin_valid": is_gstin,
    "pan": is_pan,
    "pincode": is_pincode,
    "phone_in": is_phone_in,
    "email": lambda v: bool(_EMAIL.match(str(v).strip())),
    "hs_code": lambda v: bool(_HS.match(re.sub(r"\s", "", str(v)))),
    "date": lambda v: parse_date(v) is not None,
    "amount": lambda v: parse_amount(v) is not None,
    "number": _is_number,
    "number_unit": lambda v: split_number_unit(v) is not None,
    # money-looking values (decimals, separators, currency, lakh/crore), not bare integer IDs
    "in_state": is_indian_state,
    "in_city": is_indian_city,
    "money": lambda v: parse_amount(v) is not None and bool(_MONEY_HINT.search(str(v))),
}


def is_sequence(values: list[str]) -> bool:
    """1,2,3,... row counters ("Sr No") carry no business meaning."""
    nums = []
    for v in values:
        try:
            nums.append(float(str(v)))
        except ValueError:
            return False
    return len(nums) >= 5 and all(b - a == 1 for a, b in zip(nums, nums[1:]))


def pass_rate(values: list[str], validator: str) -> float:
    vals = [v for v in values if v not in (None, "")]
    if not vals:
        return 0.0
    fn = VALIDATORS[validator]
    return sum(1 for v in vals if fn(v)) / len(vals)

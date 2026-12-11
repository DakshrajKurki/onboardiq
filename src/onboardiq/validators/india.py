"""India-specific validators and parsers: GSTIN, PAN, PIN code, +91 phones, lakh/crore amounts."""
from __future__ import annotations

import re

_GSTIN_CHARS = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
_GSTIN_RE = re.compile(r"^[0-3][0-9][A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$")
_PAN_RE = re.compile(r"^[A-Z]{3}[ABCFGHLJPT][A-Z][0-9]{4}[A-Z]$")
_PIN_RE = re.compile(r"^[1-9][0-9]{5}$")

# GST state codes (first two digits of a GSTIN)
GST_STATE_CODES = {
    "01": "Jammu and Kashmir", "02": "Himachal Pradesh", "03": "Punjab", "04": "Chandigarh",
    "05": "Uttarakhand", "06": "Haryana", "07": "Delhi", "08": "Rajasthan", "09": "Uttar Pradesh",
    "10": "Bihar", "11": "Sikkim", "12": "Arunachal Pradesh", "13": "Nagaland", "14": "Manipur",
    "15": "Mizoram", "16": "Tripura", "17": "Meghalaya", "18": "Assam", "19": "West Bengal",
    "20": "Jharkhand", "21": "Odisha", "22": "Chhattisgarh", "23": "Madhya Pradesh", "24": "Gujarat",
    "26": "Dadra and Nagar Haveli and Daman and Diu", "27": "Maharashtra", "29": "Karnataka",
    "30": "Goa", "31": "Lakshadweep", "32": "Kerala", "33": "Tamil Nadu", "34": "Puducherry",
    "35": "Andaman and Nicobar Islands", "36": "Telangana", "37": "Andhra Pradesh", "38": "Ladakh",
}


def gstin_check_char(first14: str) -> str:
    """Mod-36 check character for the first 14 characters of a GSTIN."""
    total = 0
    for i, ch in enumerate(first14.upper()):
        value = _GSTIN_CHARS.index(ch)
        product = value * (2 if i % 2 else 1)  # positions 1,3,5.. (1-indexed odd) weight 1; even weight 2
        total += product // 36 + product % 36
    return _GSTIN_CHARS[(36 - total % 36) % 36]


def clean_id(value: str) -> str:
    return re.sub(r"[\s\-./]", "", str(value)).upper()


def is_gstin_format(value: str) -> bool:
    return bool(_GSTIN_RE.match(clean_id(value)))


def is_gstin(value: str) -> bool:
    """Format check plus checksum and a known state code."""
    v = clean_id(value)
    if not _GSTIN_RE.match(v) or v[:2] not in GST_STATE_CODES:
        return False
    return gstin_check_char(v[:14]) == v[14]


def gstin_problem(value: str) -> str | None:
    v = clean_id(value)
    if not _GSTIN_RE.match(v):
        return "not a 15-character GSTIN"
    if v[:2] not in GST_STATE_CODES:
        return f"unknown state code {v[:2]}"
    expected = gstin_check_char(v[:14])
    if expected != v[14]:
        return f"checksum fails (last character should be {expected})"
    return None


def is_pan(value: str) -> bool:
    return bool(_PAN_RE.match(clean_id(value)))


def is_pincode(value: str) -> bool:
    return bool(_PIN_RE.match(re.sub(r"\s", "", str(value)).removesuffix(".0")))


def is_phone_in(value: str) -> bool:
    return normalize_phone_in(value) is not None


def normalize_phone_in(value: str) -> str | None:
    """Return E.164 (+91XXXXXXXXXX) for a valid Indian mobile/landline, else None."""
    s = str(value).strip().removesuffix(".0")
    digits = re.sub(r"\D", "", s)
    if len(digits) == 12 and digits.startswith("91"):
        digits = digits[2:]
    elif len(digits) == 11 and digits.startswith("0"):
        digits = digits[1:]
    if len(digits) != 10:
        return None
    if digits[0] in "6789":
        return "+91" + digits
    try:  # landlines and edge cases: defer to libphonenumber
        import phonenumbers

        num = phonenumbers.parse(s, "IN")
        if phonenumbers.is_valid_number(num):
            return phonenumbers.format_number(num, phonenumbers.PhoneNumberFormat.E164)
    except Exception:
        pass
    return None


_SCALE_WORDS = [
    (re.compile(r"\b(crores?|cr)\b\.?", re.I), 1e7),
    (re.compile(r"\b(lakhs?|lacs?|lac|l)\b\.?", re.I), 1e5),
    (re.compile(r"\b(thousand|k)\b", re.I), 1e3),
    (re.compile(r"\b(million|mn|m)\b", re.I), 1e6),
]
_CURRENCY = re.compile(r"(₹|rs\.?|inr|/-)", re.I)
_NUM = re.compile(r"^[+-]?\d+(\.\d+)?$")


def parse_amount(value) -> float | None:
    """Parse rupee amounts: '₹1,00,000.50', 'Rs 2.5 lakh', '1.2 Cr', '(1,000)', '45,000/-'."""
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    s = str(value).strip()
    if not s or s.lower() in {"na", "n/a", "nil", "-", "--"}:
        return None
    negative = s.startswith("(") and s.endswith(")")
    s = s.strip("()")
    s = _CURRENCY.sub("", s).strip()
    s = re.sub(r"^[^A-Za-z0-9(+\-.]+", "", s)  # leading mojibake (a rupee sign mangled by cp1252); never strip letters: "SET389" is a code, not 389
    scale = 1.0
    for pattern, factor in _SCALE_WORDS:
        if pattern.search(s):
            scale = factor
            s = pattern.sub("", s).strip()
            break
    s = s.replace(",", "").replace(" ", "")
    if s.startswith("-"):
        negative, s = True, s[1:]
    if not _NUM.match(s):
        return None
    out = float(s) * scale
    return -out if negative else out


def format_inr(amount: float) -> str:
    """Indian digit grouping: 12345678.5 -> '1,23,45,678.50'."""
    neg = amount < 0
    whole, frac = f"{abs(amount):.2f}".split(".")
    head, tail = whole[:-3], whole[-3:]
    groups = []
    while len(head) > 2:
        groups.insert(0, head[-2:])
        head = head[:-2]
    if head:
        groups.insert(0, head)
    body = ",".join(groups + [tail]) if groups else tail
    return ("-" if neg else "") + body + "." + frac


INDIAN_STATES = {v.lower() for v in GST_STATE_CODES.values()} | {
    "orissa", "pondicherry", "j&k", "jammu & kashmir", "uttaranchal", "nct of delhi", "new delhi"}

# Largest Indian cities and stone/trade hubs (extend via a pincode directory in production)
INDIAN_CITIES = {c.lower() for c in """Mumbai Delhi Bengaluru Bangalore Hyderabad Ahmedabad Chennai Kolkata Surat Pune
Jaipur Lucknow Kanpur Nagpur Indore Thane Bhopal Visakhapatnam Patna Vadodara Ghaziabad Ludhiana Agra Nashik
Faridabad Meerut Rajkot Varanasi Srinagar Aurangabad Dhanbad Amritsar Allahabad Prayagraj Ranchi Howrah Coimbatore
Jabalpur Gwalior Vijayawada Jodhpur Madurai Raipur Kota Guwahati Chandigarh Solapur Hubballi Hubli Mysuru Mysore
Tiruchirappalli Bareilly Aligarh Tiruppur Gurgaon Gurugram Moradabad Jalandhar Bhubaneswar Salem Warangal Noida
Udaipur Kishangarh Makrana Ajmer Bikaner Bhilwara Alwar Silvassa Mangaluru Mangalore Kochi Cochin Thiruvananthapuram
Dehradun Shimla Panaji Goa Puducherry Mundra Kandla Gandhidham Morbi Navi Mumbai New Delhi""".split()} | {
    "navi mumbai", "new delhi"}


def is_indian_state(value: str) -> bool:
    s = re.sub(r"^\d{2}\s*-\s*", "", str(value).strip()).lower()  # "08-Rajasthan" -> "rajasthan"
    return s in INDIAN_STATES


def is_indian_city(value: str) -> bool:
    return str(value).strip().lower() in INDIAN_CITIES

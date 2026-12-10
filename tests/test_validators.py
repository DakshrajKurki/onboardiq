from datetime import date

from onboardiq.validators import (
    VALIDATORS, detect_date_order, format_inr, gstin_check_char, gstin_problem, is_gstin, is_pan,
    normalize_phone_in, parse_amount, parse_date, split_number_unit,
)


def test_gstin_checksum_documented_example():
    assert gstin_check_char("27AAPFU0939F1Z") == "V"
    assert is_gstin("27AAPFU0939F1ZV")


def test_widely_copied_gstin_example_fails_checksum():
    # The example that circulates online is not a valid GSTIN; we must flag it.
    assert not is_gstin("27AABCU9603R1ZM")
    assert "checksum" in gstin_problem("27AABCU9603R1ZM")


def test_pan_format():
    assert is_pan("AAPFU0939F")
    assert not is_pan("AAPFU0939")


def test_amounts_indian_formats():
    assert parse_amount("₹1,00,000.50") == 100000.5
    assert parse_amount("Rs 2.5 lakh") == 250000
    assert parse_amount("1.2 Cr") == 12_000_000
    assert parse_amount("(1,000)") == -1000
    assert parse_amount("45,000/-") == 45000
    assert parse_amount("?1,23,456.00") == 123456  # rupee sign mangled by cp1252
    assert parse_amount("25 MT") is None
    assert format_inr(12345678.5) == "1,23,45,678.50"


def test_dates_dmy_first_and_ambiguity():
    assert parse_date("12/03/2026") == date(2026, 3, 12)
    assert parse_date("03/25/2026") == date(2026, 3, 25)  # 25 can't be a month
    assert parse_date("12-Mar-2026") == date(2026, 3, 12)
    assert parse_date("45000") is None  # plain numbers are not dates...
    assert parse_date("45000", allow_serial=True) == date(2023, 3, 15)  # ...unless explicitly Excel serials
    assert detect_date_order(["03/25/2026", "04/13/2026"]) == "MDY"


def test_phone_and_units():
    assert normalize_phone_in("098290 12345") == "+919829012345"
    assert normalize_phone_in("+91-9829012345") == "+919829012345"
    assert normalize_phone_in("12345") is None
    assert split_number_unit("25.5 mt") == (25.5, "MT")
    assert split_number_unit("120 sft") == (120.0, "SQFT")


def test_gazetteers():
    assert VALIDATORS["in_state"]("08-Rajasthan")
    assert VALIDATORS["in_city"]("Kishangarh")
    assert not VALIDATORS["in_state"]("Hot")

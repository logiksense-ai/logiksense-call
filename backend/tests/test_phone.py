"""Phone normalisation.

These cases encode the defect that made the old implementation unsafe: it
prepended ``+1`` to any ten-digit number and ``+`` to anything else, so an
Australian mobile became a US number and an invalid number became a dialable
one. Nothing here may be satisfied by a length check.
"""
from __future__ import annotations

import phonenumbers
import pytest

from app.core.phone import ParsedPhone, normalise_phone, region_for_e164

# Ofcom's drama range (07700 900xxx) is deliberately not a valid number, so a
# valid UK mobile comes from the numbering library's own example instead.
_GB_MOBILE = phonenumbers.example_number_for_type("GB", phonenumbers.PhoneNumberType.MOBILE)
GB_MOBILE_NATIONAL = phonenumbers.format_number(_GB_MOBILE, phonenumbers.PhoneNumberFormat.NATIONAL)
GB_MOBILE_E164 = phonenumbers.format_number(_GB_MOBILE, phonenumbers.PhoneNumberFormat.E164)


@pytest.mark.parametrize(
    ("raw", "region", "expected_e164", "expected_country"),
    [
        ("+61491570156", None, "+61491570156", "AU"),
        ("+61 491 570 156", None, "+61491570156", "AU"),
        ("(202) 555-0123", "US", "+12025550123", "US"),
        ("0491570156", "AU", "+61491570156", "AU"),
        (GB_MOBILE_NATIONAL, "GB", GB_MOBILE_E164, "GB"),
        # Digits-only E.164 is recovered because the numbering plan validates it.
        ("61491570156", None, "+61491570156", "AU"),
        ("12025550123", None, "+12025550123", "US"),
    ],
)
def test_valid_numbers_normalise(raw, region, expected_e164, expected_country):
    result = normalise_phone(raw, region)
    assert result.is_valid
    assert result.e164 == expected_e164
    assert result.country == expected_country


@pytest.mark.parametrize(
    ("raw", "region"),
    [
        # Ambiguous national format with no country: the old code guessed +1.
        ("2025550123", None),
        ("0491570156", None),
        ("12345", None),
        ("", None),
        ("not a phone", None),
        # Valid-looking but not assigned in the AU plan.
        ("+61999999999", None),
        # Right length for the region, wrong plan.
        ("0000000000", "AU"),
        # Ofcom reserves 07700 900xxx for drama; it is not a real subscriber.
        ("07700 900123", "GB"),
    ],
)
def test_unparseable_numbers_are_rejected_not_guessed(raw, region):
    result = normalise_phone(raw, region)
    assert not result.is_valid
    assert result.e164 is None
    assert result.error, "a rejection must explain itself to the operator"


def test_ten_digit_us_number_is_not_assumed_to_be_us():
    """The specific regression: length must never imply a country."""
    assert normalise_phone("2025550123").e164 is None
    assert normalise_phone("2025550123", "US").e164 == "+12025550123"


def test_number_type_is_read_from_the_plan():
    assert normalise_phone("+61491570156").number_type == "mobile"
    assert normalise_phone("+61255504300").number_type == "fixed_line"


def test_premium_and_pager_numbers_are_not_dialable():
    # The numbering library's own example, so no real service is written here.
    example = phonenumbers.example_number_for_type("AU", phonenumbers.PhoneNumberType.PREMIUM_RATE)
    premium = normalise_phone(phonenumbers.format_number(example, phonenumbers.PhoneNumberFormat.E164))
    assert premium.is_valid
    assert premium.number_type == "premium_rate"
    assert not premium.is_dialable


def test_region_for_e164_supplies_a_default_from_a_caller_id():
    assert region_for_e164("+61491570156") == "AU"
    assert region_for_e164("+12025550123") == "US"
    assert region_for_e164("garbage") is None


def test_parsed_phone_is_immutable():
    result = normalise_phone("+61491570156")
    with pytest.raises(Exception):
        result.e164 = "+10000000000"  # type: ignore[misc]

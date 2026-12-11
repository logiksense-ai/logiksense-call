"""The calling-hours law (Telemarketing and Research Calls Industry Standard
2017, s 8) as a floor under every campaign."""
from __future__ import annotations

from datetime import date, datetime, time, timezone
from zoneinfo import ZoneInfo

import pytest

from app.core.places import zone_from_place
from app.models import Campaign, CampaignStatus, Customer, Provider, Role
from app.services import calling_law, dialer
from tests.fictional_numbers import MOBILES

SYDNEY = ZoneInfo("Australia/Sydney")
PERTH = ZoneInfo("Australia/Perth")
MOBILE = MOBILES[1]
SYDNEY_LANDLINE = "+61255503000"


def _at(zone: ZoneInfo, *args) -> datetime:
    return datetime(*args, tzinfo=zone).astimezone(timezone.utc)


# ----------------------------------------------------------------- holidays
def test_the_seven_national_holidays_of_2026_and_their_substitutes():
    holidays = calling_law.au_national_holidays(2026)
    expected = {
        date(2026, 1, 1),   # New Year's Day, Thursday
        date(2026, 1, 26),  # Australia Day, Monday
        date(2026, 4, 3),   # Good Friday
        date(2026, 4, 6),   # Easter Monday
        date(2026, 4, 25),  # Anzac Day, a Saturday ...
        date(2026, 4, 27),  # ... so the Monday any state may give in lieu
        date(2026, 12, 25),  # Christmas Day, Friday
        date(2026, 12, 26),  # Boxing Day, a Saturday ...
        date(2026, 12, 28),  # ... given on the Monday
    }
    assert holidays == expected


def test_a_christmas_on_saturday_moves_both_days_to_the_next_weekdays():
    holidays = calling_law.au_national_holidays(2027)
    # 25 December 2027 is a Saturday and Boxing Day a Sunday.
    assert {date(2027, 12, 27), date(2027, 12, 28)} <= holidays
    # Easter 2027 is 28 March.
    assert {date(2027, 3, 26), date(2027, 3, 29)} <= holidays


def test_anzac_day_on_easter_monday_moves_to_the_tuesday():
    # Easter Sunday 2011 was 24 April, so Easter Monday was Anzac Day.
    holidays = calling_law.au_national_holidays(2011)
    assert {date(2011, 4, 25), date(2011, 4, 26)} <= holidays


# -------------------------------------------------------------------- hours
@pytest.mark.parametrize(
    ("local", "lawful"),
    [
        ((2026, 9, 16, 8, 59), False),  # Wednesday, before 9 am
        ((2026, 9, 16, 9, 0), True),
        ((2026, 9, 16, 19, 59), True),
        ((2026, 9, 16, 20, 0), False),  # 8 pm is already too late
        ((2026, 9, 19, 16, 59), True),  # Saturday
        ((2026, 9, 19, 17, 0), False),
        ((2026, 9, 20, 12, 0), False),  # Sunday, at any hour
        ((2026, 12, 28, 12, 0), False),  # Boxing Day in lieu
    ],
)
def test_hours_for_someone_known_to_live_in_sydney(local, lawful):
    zones = calling_law.residence_zones(SYDNEY_LANDLINE, "Australia/Sydney")
    assert calling_law.lawful_at(_at(SYDNEY, *local), zones) is lawful


def test_a_mobile_with_no_known_home_must_be_lawful_everywhere_it_could_be():
    zones = calling_law.residence_zones(MOBILE, None)
    # 9:30 in Sydney is 7:30 in Perth.
    assert not calling_law.lawful_at(_at(SYDNEY, 2026, 9, 16, 9, 30), zones)
    # Telling us they live in Sydney opens it.
    assert calling_law.lawful_at(
        _at(SYDNEY, 2026, 9, 16, 9, 30), calling_law.residence_zones(MOBILE, "NSW")
    )
    # And mid-afternoon in Sydney is lawful in every zone.
    assert calling_law.lawful_at(_at(SYDNEY, 2026, 9, 16, 15, 0), zones)


def test_numbers_outside_australia_get_no_australian_rule():
    assert calling_law.residence_zones("+12025550123", None) is None
    assert calling_law.lawful_at(_at(SYDNEY, 2026, 9, 20, 3, 0), None)


def test_states_and_zones_both_name_a_place():
    assert zone_from_place("WA") == "Australia/Perth"
    assert zone_from_place(" victoria ") == "Australia/Melbourne"
    assert zone_from_place("Australia/Darwin") == "Australia/Darwin"
    assert zone_from_place("Narnia") is None
    assert zone_from_place("") is None


# --------------------------------------------------- the floor under campaigns
@pytest.fixture
def campaign(db, tenant_factory, user_factory):
    tenant = tenant_factory()
    owner = user_factory(tenant, Role.ADMIN)
    row = Campaign(
        tenant_id=tenant.id,
        name="Every day, all day",
        provider=Provider.SIGNALWIRE,
        status=CampaignStatus.RUNNING,
        created_by_user_id=owner.id,
        agent_prompt="Hello.",
        # As wide as a campaign can be: only the law narrows it.
        calling_window_start=time(0, 0),
        calling_window_end=time(23, 59),
        calling_days=[1, 2, 3, 4, 5, 6, 7],
        default_timezone="Australia/Sydney",
    )
    db.add(row)
    db.flush()
    return row


def _contact(db, campaign, *, e164, home=None) -> Customer:
    customer = Customer(
        tenant_id=campaign.tenant_id,
        external_id=e164,
        first_name="Robin",
        phone_raw=e164,
        phone_e164=e164,
        timezone=home,
    )
    db.add(customer)
    db.flush()
    return customer


def test_no_campaign_setting_opens_a_sunday(db, campaign):
    contact = _contact(db, campaign, e164=SYDNEY_LANDLINE, home="Australia/Sydney")
    sunday_noon = _at(SYDNEY, 2026, 9, 20, 12, 0)

    assert dialer.window_block(campaign, contact, now=sunday_noon) == (
        dialer.SkipReason.OUTSIDE_LAWFUL_HOURS
    )


def test_the_next_opening_skips_a_long_weekend(db, campaign):
    contact = _contact(db, campaign, e164=SYDNEY_LANDLINE, home="Australia/Sydney")
    # Christmas Eve 2026, a Thursday, after 8 pm. Friday is Christmas, the
    # Saturday Boxing Day, Sunday is never lawful and Monday is in lieu.
    evening = _at(SYDNEY, 2026, 12, 24, 20, 30)

    opening = dialer.next_lawful_opening(campaign, contact, now=evening)

    assert opening == _at(SYDNEY, 2026, 12, 29, 9, 0)


def test_the_next_opening_for_a_mobile_waits_for_the_westernmost_zone(db, campaign):
    contact = _contact(db, campaign, e164=MOBILE)
    early = _at(SYDNEY, 2026, 9, 16, 9, 0)

    opening = dialer.next_lawful_opening(campaign, contact, now=early)

    # The Cocos Islands (UTC+6:30) are the last zone a mobile could be in to open.
    assert opening == _at(ZoneInfo("Indian/Cocos"), 2026, 9, 16, 9, 0)
    assert opening.astimezone(PERTH).hour >= 9
    assert dialer.within_calling_window(campaign, contact, now=opening)
    # Before then, the reason says what would open more hours.
    assert dialer.window_block(campaign, contact, now=early) == (
        dialer.SkipReason.OUTSIDE_LAWFUL_HOURS_UNPLACED
    )


def test_an_overseas_contact_follows_only_the_campaign(db, campaign):
    contact = _contact(db, campaign, e164="+12025550123", home="America/New_York")
    sunday_3am = datetime(2026, 9, 20, 3, 0, tzinfo=ZoneInfo("America/New_York"))

    assert dialer.window_block(campaign, contact, now=sunday_3am) is None

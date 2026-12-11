"""When the law allows an automated outbound call to a person.

A floor under every campaign's own calling hours: an operator can narrow it
but never widen it. Australia first, from the Telecommunications (Telemarketing
and Research Calls) Industry Standard 2017, s 8:

* weekdays 9 am to 8 pm, Saturdays 9 am to 5 pm, never on a Sunday;
* never on a national public holiday (New Year's Day, Australia Day, Good
  Friday, Easter Monday, Anzac Day, Christmas Day, Boxing Day) or on a
  weekday holiday given in lieu of one;
* judged at the time where the account-holder usually lives.

Where they live is rarely known. A contact's own time zone is used when it
was given; otherwise the call must be lawful in *every* zone the number could
be in. A mobile can be anywhere in the country, so its hours are the overlap
of all of them: narrower, and never wrong. Giving contacts a state or time
zone on import is what opens the full hours.

States differ on which weekday they give in lieu of a weekend holiday, and on
whether they give one at all. Every weekday any state could give is treated
as a holiday here: a lost calling day costs less than an unlawful call.
"""
from __future__ import annotations

from datetime import date, datetime, time, timedelta
from functools import lru_cache
from typing import Iterable, Optional, Sequence
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import phonenumbers
from dateutil.easter import easter
from phonenumbers import timezone as phone_timezone

from app.core.places import AU_STATE_ZONES, zone_from_place

#: (first allowed time, first disallowed time) by ISO weekday; absent = never.
_AU_HOURS: dict[int, tuple[time, time]] = {
    **{day: (time(9, 0), time(20, 0)) for day in (1, 2, 3, 4, 5)},
    6: (time(9, 0), time(17, 0)),
}

# --------------------------------------------------------------- holidays
@lru_cache(maxsize=64)
def au_national_holidays(year: int) -> frozenset[date]:
    """The days s 8(3) forbids calling on, in lieu days included."""
    easter_sunday = easter(year)
    observed = (
        date(year, 1, 1),
        date(year, 1, 26),
        easter_sunday - timedelta(days=2),
        easter_sunday + timedelta(days=1),
        date(year, 4, 25),
        date(year, 12, 25),
        date(year, 12, 26),
    )
    taken: set[date] = set()
    for day in observed:
        if day.isoweekday() >= 6 or day in taken:
            # A weekend holiday, or one that coincides with another (Anzac
            # Day on Easter Monday), moves to the next free weekday.
            taken.add(day)
            substitute = day + timedelta(days=1)
            while substitute.isoweekday() >= 6 or substitute in taken:
                substitute += timedelta(days=1)
            taken.add(substitute)
        else:
            taken.add(day)
    return frozenset(taken)


def _au_lawful_locally(local: datetime) -> bool:
    if local.date() in au_national_holidays(local.year):
        return False
    hours = _AU_HOURS.get(local.isoweekday())
    return hours is not None and hours[0] <= local.time() < hours[1]


# ---------------------------------------------------------------- residence
def _zones(names: Iterable[str]) -> tuple[ZoneInfo, ...]:
    zones = []
    for name in names:
        if not name or name == "Etc/Unknown":
            continue
        try:
            zones.append(ZoneInfo(name))
        except (ZoneInfoNotFoundError, ValueError):
            continue
    return tuple(zones)


def residence_zones(e164: Optional[str], home_zone: Optional[str]) -> Optional[tuple[ZoneInfo, ...]]:
    """The zones a call to this person must be lawful in, or ``None`` when no
    calling-hours law is applied to their number.

    ``home_zone`` is where they are known to live, when the contact says so.
    """
    if not e164:
        return None
    try:
        parsed = phonenumbers.parse(e164, None)
    except phonenumbers.NumberParseException:
        return None
    if phonenumbers.region_code_for_number(parsed) != "AU":
        return None
    known = _zones([zone_from_place(home_zone) or ""])
    if known:
        return known
    possible = _zones(phone_timezone.time_zones_for_number(parsed))
    # A number the plan cannot place could be anywhere in the country.
    return possible or _zones(sorted(set(AU_STATE_ZONES.values())))


# ------------------------------------------------------------------ checks
def lawful_at(moment: datetime, zones: Optional[Sequence[ZoneInfo]]) -> bool:
    """May the call be made at this instant? ``zones`` from residence_zones."""
    if zones is None:
        return True
    return all(_au_lawful_locally(moment.astimezone(zone)) for zone in zones)


def lawful_openings(start: datetime, zones: Sequence[ZoneInfo], *, days: int) -> list[datetime]:
    """Instants at which lawful hours begin in any of the zones, from the
    local day containing ``start`` for ``days`` days. The opening of an
    overlap of windows is always one of their openings, so the next lawful
    moment is among these."""
    openings = []
    for zone in zones:
        first = start.astimezone(zone).date()
        for offset in range(days + 1):
            day = first + timedelta(days=offset)
            hours = _AU_HOURS.get(day.isoweekday())
            if hours:
                openings.append(datetime.combine(day, hours[0], tzinfo=zone))
    return openings

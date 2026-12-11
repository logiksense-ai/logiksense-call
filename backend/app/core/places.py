"""Where a person is, from what an import or a form says about it."""
from __future__ import annotations

from typing import Optional
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

#: The states and territories, by every name an import is likely to use.
AU_STATE_ZONES: dict[str, str] = {
    "nsw": "Australia/Sydney",
    "new south wales": "Australia/Sydney",
    "act": "Australia/Sydney",
    "australian capital territory": "Australia/Sydney",
    "vic": "Australia/Melbourne",
    "victoria": "Australia/Melbourne",
    "tas": "Australia/Hobart",
    "tasmania": "Australia/Hobart",
    "qld": "Australia/Brisbane",
    "queensland": "Australia/Brisbane",
    "sa": "Australia/Adelaide",
    "south australia": "Australia/Adelaide",
    "nt": "Australia/Darwin",
    "northern territory": "Australia/Darwin",
    "wa": "Australia/Perth",
    "western australia": "Australia/Perth",
}


def zone_from_place(value: Optional[str]) -> Optional[str]:
    """An IANA zone from what an import or a form supplied: the zone itself
    ("Australia/Perth") or an Australian state ("WA", "Victoria")."""
    text = (value or "").strip()
    if not text:
        return None
    state = AU_STATE_ZONES.get(text.lower())
    if state:
        return state
    try:
        ZoneInfo(text)
    except (ZoneInfoNotFoundError, ValueError):
        return None
    return text

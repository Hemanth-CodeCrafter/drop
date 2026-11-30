"""Shift definitions and session-date resolution, including midnight-crossing shifts.
Shift boundaries are CONFIGURATION (business decision #17 unconfirmed), never constants."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from .timeslot import IST


@dataclass(frozen=True)
class ShiftDef:
    name: str
    start: time
    end: time  # exclusive; end <= start means the shift crosses midnight

    def __post_init__(self):
        if self.start == self.end:
            raise ValueError("start and end must differ")

    @property
    def crosses_midnight(self) -> bool:
        return self.end < self.start

    def contains(self, t: time) -> bool:
        if self.crosses_midnight:
            return t >= self.start or t < self.end
        return self.start <= t < self.end


def _minutes(t: time) -> int:
    return t.hour * 60 + t.minute


def validate_shifts(shifts: list[ShiftDef]) -> None:
    """Shifts must not overlap (sampled per minute of the day)."""
    owner: dict[int, str] = {}
    for s in shifts:
        for m in range(1440):
            if s.contains(time(m // 60, m % 60)):
                if m in owner:
                    raise ValueError(f"Shifts '{owner[m]}' and '{s.name}' overlap")
                owner[m] = s.name


def resolve_session(instant: datetime, shifts: list[ShiftDef], tz: str = IST) -> tuple[ShiftDef, date] | None:
    """(shift, session_date) for an instant. For a midnight-crossing shift the session date is the
    day the shift STARTED, so 01:30 on Nov 8 inside an 8PM-2AM shift belongs to Nov 7."""
    if instant.tzinfo is None:
        raise ValueError("instant must be timezone-aware")
    local = instant.astimezone(ZoneInfo(tz))
    for s in shifts:
        if s.contains(local.time()):
            d = local.date()
            if s.crosses_midnight and local.time() < s.end:
                d -= timedelta(days=1)
            return s, d
    return None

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
        if self.start.tzinfo is not None or self.end.tzinfo is not None:
            raise ValueError("Shift boundaries must be local wall-clock times")
        if self.start == self.end:
            raise ValueError("start and end must differ")

    @property
    def crosses_midnight(self) -> bool:
        return self.end < self.start

    def contains(self, t: time) -> bool:
        if self.crosses_midnight:
            return t >= self.start or t < self.end
        return self.start <= t < self.end


def _micros(t: time) -> int:
    return ((t.hour * 60 + t.minute) * 60 + t.second) * 1_000_000 + t.microsecond


def validate_shifts(shifts: list[ShiftDef]) -> None:
    """Exact half-open interval overlap check, including overnight and sub-minute windows."""
    intervals = []
    for shift in shifts:
        a, b = _micros(shift.start), _micros(shift.end)
        segments = [(a,b)] if a<b else [(a,86_400_000_000),(0,b)]
        intervals.extend((start,end,shift.name) for start,end in segments if start<end)
    intervals.sort()
    for previous,current in zip(intervals,intervals[1:]):
        if current[0] < previous[1]:
            raise ValueError(f"Shifts '{previous[2]}' and '{current[2]}' overlap")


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

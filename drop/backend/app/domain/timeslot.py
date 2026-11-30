from datetime import datetime
from zoneinfo import ZoneInfo

IST = "Asia/Kolkata"


def _h(hour: int) -> str:
    return f"{hour % 12 or 12}{'AM' if hour % 24 < 12 else 'PM'}"


def time_slot(first_start: datetime, tz: str = IST) -> str:
    """Hourly slot label of the task's FIRST start (e.g. 11:45 -> '11AM-12PM')."""
    if first_start.tzinfo is None:
        raise ValueError("first_start must be timezone-aware")
    h = first_start.astimezone(ZoneInfo(tz)).hour
    return f"{_h(h)}-{_h(h + 1)}"

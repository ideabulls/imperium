"""Imperium runs on West Africa Time. All business rules use these helpers."""

from datetime import datetime
from zoneinfo import ZoneInfo

WAT = ZoneInfo("Africa/Lagos")


def now_wat() -> datetime:
    return datetime.now(WAT)

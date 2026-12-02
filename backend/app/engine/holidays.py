"""Holiday calendar for the baseline holiday term (list comes from config: baseline.holidays)."""

from __future__ import annotations

from datetime import date, timedelta


def easter(year: int) -> date:
    a, b, c = year % 19, year // 100, year % 100
    d, e = b // 4, b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = c // 4, c % 4
    ell = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * ell) // 451
    month = (h + ell - 7 * m + 114) // 31
    return date(year, month, ((h + ell - 7 * m + 114) % 31) + 1)


def _nth_weekday(year: int, month: int, weekday: int, n: int) -> date:
    d = date(year, month, 1)
    return d + timedelta(days=(weekday - d.weekday()) % 7 + 7 * (n - 1))


def _last_monday(year: int, month: int) -> date:
    d = date(year, month + 1, 1) - timedelta(days=1) if month < 12 else date(year, 12, 31)
    return d - timedelta(days=d.weekday())


def holiday_dates(year: int, names: list[str]) -> list[date]:
    table = {
        "new_years": lambda y: date(y, 1, 1),
        "easter": easter,
        "memorial_day": lambda y: _last_monday(y, 5),
        "july_4": lambda y: date(y, 7, 4),
        "labor_day": lambda y: _nth_weekday(y, 9, 0, 1),
        "halloween": lambda y: date(y, 10, 31),
        "thanksgiving": lambda y: _nth_weekday(y, 11, 3, 4),
        "christmas": lambda y: date(y, 12, 25),
    }
    return [table[n](year) for n in names if n in table]


def is_holiday_week(week_ending: date, names: list[str]) -> bool:
    start = week_ending - timedelta(days=6)
    return any(
        start <= h <= week_ending for y in {start.year, week_ending.year} for h in holiday_dates(y, names)
    )

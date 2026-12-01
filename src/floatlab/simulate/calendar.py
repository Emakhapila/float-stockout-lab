"""Calendar effects on demand. All are assumptions (DL-003: CBK monthly data
is flat, so within-month and weekly patterns cannot be calibrated)."""

from __future__ import annotations

from datetime import date

# Mon..Sun, mean 1
DAY_OF_WEEK = (1.00, 0.95, 0.95, 0.97, 1.08, 1.12, 0.93)

# Months whose first two weeks are school-fee weeks in Kenya's calendar
SCHOOL_FEE_MONTHS = frozenset({1, 5, 9})

# Payday window, widened in DL-005 from 28th-3rd. Unsourced: a sensitivity knob.
PAYDAY_FROM_DAY = 25
PAYDAY_TO_DAY = 5
PAYDAY_MULTIPLIER = 1.12
MID_MONTH_MULTIPLIER = 0.92


def is_payday_window(day: date) -> bool:
    """Days when salaries land and cash demand peaks (25th to 5th)."""
    return day.day >= PAYDAY_FROM_DAY or day.day <= PAYDAY_TO_DAY


def day_of_month_multiplier(day: date) -> float:
    """Payday peak around month end, mid-month lull."""
    if is_payday_window(day):
        return PAYDAY_MULTIPLIER
    if 10 <= day.day <= 20:
        return MID_MONTH_MULTIPLIER
    return 1.0


def holiday_multiplier(day: date) -> float:
    """Pre-Christmas cash demand."""
    if day.month == 12 and 22 <= day.day <= 24:
        return 1.25
    return 1.0


def demand_multiplier(day: date) -> float:
    return DAY_OF_WEEK[day.weekday()] * day_of_month_multiplier(day) * holiday_multiplier(day)


def is_school_fee_week(day: date) -> bool:
    return day.month in SCHOOL_FEE_MONTHS and day.day <= 14

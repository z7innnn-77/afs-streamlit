"""Cash settlement on the AFS weekday trading calendar."""

from datetime import date, timedelta

T2 = 2


def next_weekday(day):
    day += timedelta(days=1)
    while day.weekday() >= 5:
        day += timedelta(days=1)
    return day


def due_day(filled_at):
    return next_weekday(next_weekday(date.fromisoformat(filled_at[:10])))


def settle_through(pending, day):
    """Remove matured amounts once, even if the same quote is retried."""
    due = [date_key for date_key in pending if date_key <= day]
    return sum(sum(pending.pop(date_key)) for date_key in due)

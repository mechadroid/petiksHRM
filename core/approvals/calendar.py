"""Working days. A stand-in until the Leave module brings real work calendars and holidays."""
import datetime as dt

from django.conf import settings
from django.utils import timezone


def end_of_working_day_after(start, days):
    """End of the n-th working day after `start` (an aware datetime)."""
    day = timezone.localtime(start).date()
    while days > 0:
        day += dt.timedelta(days=1)
        if day.weekday() in settings.WORKING_WEEKDAYS:
            days -= 1
    return timezone.make_aware(dt.datetime.combine(day, dt.time(23, 59, 59)))

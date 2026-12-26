"""Working days. A stand-in until the Leave module brings real work calendars and holidays."""
import datetime as dt

from django.conf import settings
from django.utils import timezone


_resolver = None


def set_resolver(function):
    """function(employee, date) -> bool. The Leave module supplies real calendars."""
    global _resolver
    _resolver = function


def end_of_working_day_after(start, days, employee=None):
    """End of the n-th working day after `start` (an aware datetime)."""
    day = timezone.localtime(start).date()
    looked = 0
    while days > 0 and looked < 366:
        day += dt.timedelta(days=1)
        looked += 1
        if _resolver and employee:
            working = _resolver(employee, day)
        else:
            working = day.weekday() in settings.WORKING_WEEKDAYS
        if working:
            days -= 1
    return timezone.make_aware(dt.datetime.combine(day, dt.time(23, 59, 59)))

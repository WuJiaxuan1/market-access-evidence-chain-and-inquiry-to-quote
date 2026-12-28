"""Business reference numbers for inquiries and quotes.

The number a salesperson reads out loud or pastes into an email has to be
recognisable on its own: a date plus the running sequence of that day.  The
database keeps the UUID primary key; this module only produces the label.
"""
from datetime import date, datetime

from django.utils import timezone

INQUIRY_PREFIX = "INQ"
QUOTE_PREFIX = "QT"
MAX_ATTEMPTS = 50


def _day(value):
    """Local calendar day of a timestamp; today when nothing is given."""
    if isinstance(value, datetime):
        if timezone.is_aware(value):
            return timezone.localtime(value).date()
        return value.date()
    if isinstance(value, date):
        return value
    return timezone.localtime().date()


def _format(prefix, day, sequence):
    return f"{prefix}-{day.strftime('%Y%m%d')}-{sequence:03d}"


def _next_number(prefix, day, taken):
    """Lowest unused sequence number for the given prefix and day."""
    sequence = 1
    for _ in range(MAX_ATTEMPTS):
        candidate = _format(prefix, day, sequence)
        if candidate not in taken:
            return candidate
        sequence += 1
    raise RuntimeError(f"{prefix} 编号超出当日可用序号上限（{day:%Y%m%d}）")


def next_inquiry_reference(reference_date=None):
    """Return the next `INQ-YYYYMMDD-NNN` label for the given day."""
    from .models import Inquiry

    day = _day(reference_date)
    taken = set(
        Inquiry.objects.filter(reference__startswith=f"{INQUIRY_PREFIX}-{day:%Y%m%d}-").values_list("reference", flat=True)
    )
    return _next_number(INQUIRY_PREFIX, day, taken)


def next_quote_number(created_at=None):
    """Return the next `QT-YYYYMMDD-NNN` label for the given day."""
    from .models import Quote

    day = _day(created_at)
    taken = set(
        Quote.objects.filter(quote_number__startswith=f"{QUOTE_PREFIX}-{day:%Y%m%d}-").values_list("quote_number", flat=True)
    )
    return _next_number(QUOTE_PREFIX, day, taken)

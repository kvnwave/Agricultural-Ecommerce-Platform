from django import template
from django.utils import timezone

register = template.Library()


def _plural(count, unit):
    return f"{count} {unit}{'' if count == 1 else 's'} ago"


@register.filter
def age_since(value):
    """Human age for card badges in one unit: "just now", "2 hours ago", "1 day ago".

    Django's ``timesince`` reports every unit above the largest one
    ("18 hours, 59 minutes ago"), which is too long for a card badge and reads
    like a precise timestamp rather than a rough age.
    """

    if not value:
        return ""
    seconds = (timezone.now() - value).total_seconds()
    if seconds < 60:
        return "just now"

    minutes = int(seconds // 60)
    if minutes < 60:
        return _plural(minutes, "minute")

    hours = int(seconds // 3600)
    if hours < 24:
        return _plural(hours, "hour")

    days = int(seconds // 86400)
    if days < 7:
        return _plural(days, "day")
    if days < 30:
        return _plural(days // 7, "week")
    if days < 365:
        return _plural(days // 30, "month")
    return _plural(days // 365, "year")

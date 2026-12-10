from django import template
from django.utils import timezone
from django.utils.formats import date_format
from django.utils.translation import ngettext

register = template.Library()


@register.filter
def short_since(value):
    """A compact "9 min ago" for a log row.

    Django's ``timesince`` says "1 hour, 36 minutes", which is too long for a
    row that already carries the date. This keeps one unit and falls back to
    the day once a week has passed.
    """

    if not value:
        return ""

    seconds = max(int((timezone.now() - value).total_seconds()), 0)
    if seconds < 3600:
        minutes = max(seconds // 60, 1)
        return ngettext("%(n)s min ago", "%(n)s min ago", minutes) % {
            "n": minutes
        }
    if seconds < 86400:
        hours = seconds // 3600
        return ngettext("%(n)s hr ago", "%(n)s hr ago", hours) % {"n": hours}
    if seconds < 604800:
        days = seconds // 86400
        return ngettext("%(n)s day ago", "%(n)s days ago", days) % {
            "n": days
        }
    return date_format(timezone.localtime(value).date(), "M j")

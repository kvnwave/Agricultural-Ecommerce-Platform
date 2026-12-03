from django import template
from django.utils import timezone
from django.utils.translation import gettext, ngettext

register = template.Library()


def _ago(count, unit):
    """One translated unit, with the count in the translator's order.

    Each branch spells its own msgid so the catalog can extract them; a built
    string would never reach the .po file.
    """

    if unit == "minute":
        text = ngettext("%(n)s minute ago", "%(n)s minutes ago", count)
    elif unit == "hour":
        text = ngettext("%(n)s hour ago", "%(n)s hours ago", count)
    elif unit == "day":
        text = ngettext("%(n)s day ago", "%(n)s days ago", count)
    elif unit == "week":
        text = ngettext("%(n)s week ago", "%(n)s weeks ago", count)
    elif unit == "month":
        text = ngettext("%(n)s month ago", "%(n)s months ago", count)
    else:
        text = ngettext("%(n)s year ago", "%(n)s years ago", count)
    return text % {"n": count}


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
        return gettext("just now")

    minutes = int(seconds // 60)
    if minutes < 60:
        return _ago(minutes, "minute")

    hours = int(seconds // 3600)
    if hours < 24:
        return _ago(hours, "hour")

    days = int(seconds // 86400)
    if days < 7:
        return _ago(days, "day")
    if days < 30:
        return _ago(days // 7, "week")
    if days < 365:
        return _ago(days // 30, "month")
    return _ago(days // 365, "year")

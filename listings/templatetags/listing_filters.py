from django import template
from django.utils import timezone
from django.utils.timesince import timesince

register = template.Library()


@register.filter
def age_since(value):
    """Human age for card badges: "just now", then "2 days ago".

    Only the largest unit is kept. ``timesince`` returns "20 hours, 30
    minutes"; in the corner of a two-column mobile card that is wider than the
    space next to the save button, so the smaller unit was being clipped.
    """

    if not value:
        return ""
    delta = timezone.now() - value
    if delta.total_seconds() < 60:
        return "just now"
    return f"{timesince(value).split(',')[0]} ago"

from django import template
from django.utils import timezone
from django.utils.timesince import timesince

register = template.Library()


@register.filter
def age_since(value):
    """Human age for card badges: "just now", then "2 days ago"."""

    if not value:
        return ""
    delta = timezone.now() - value
    if delta.total_seconds() < 60:
        return "just now"
    return f"{timesince(value)} ago"

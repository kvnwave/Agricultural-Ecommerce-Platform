"""The ``can`` filter, so a template hides a link by the power it needs."""

from django import template

from config.permissions import has_capability

register = template.Library()


@register.filter
def can(user, capability):
    """True when ``user`` holds the named power; a typo hides the link."""

    try:
        return has_capability(user, capability)
    except ValueError:
        return False

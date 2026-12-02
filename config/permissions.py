"""Every staff power, named once, so a page asks for the one it needs.

The staff panel grew on a single check — ``is_staff`` — that answered three
different questions: may this account read the market data, moderate listings
and complaints, or create staff accounts? A page should ask for a power, not for
a flag. Every power still resolves to the staff flag today, so nothing changes
on screen yet.
"""

from functools import wraps

from django.contrib.admin.views.decorators import staff_member_required
from django.core.exceptions import PermissionDenied

# The pricing queue, the complaint queue and the system report.
MANAGE_MARKET_DATA = "manage_market_data"
# Suspending an account, switching its role, settling a report or a flag.
MODERATE_LISTINGS = "moderate_listings"
# Creating a staff account that has no usable password yet.
CREATE_STAFF = "create_staff"

CAPABILITIES = (MANAGE_MARKET_DATA, MODERATE_LISTINGS, CREATE_STAFF)


def has_capability(user, capability):
    """Whether ``user`` holds one named power.

    The staff flag still answers every one of them: this commit only moves the
    question, so no page behaves differently until a role is added.
    """

    if capability not in CAPABILITIES:
        raise ValueError(f"Unknown capability {capability!r}.")
    if not user.is_authenticated:
        return False
    return bool(user.is_staff)


def capability_required(capability):
    """Reach a staff page only with the power it asks for.

    ``staff_member_required`` still sends an anonymous visitor, and a signed-in
    non-staff account, to the admin login exactly as before. The capability
    check only refuses a staff account without that specific power, which cannot
    happen until a role holds one power but not the other.
    """

    def decorator(view):
        @staff_member_required
        @wraps(view)
        def wrapper(request, *args, **kwargs):
            if not has_capability(request.user, capability):
                raise PermissionDenied(
                    "This account does not have access to this page."
                )
            return view(request, *args, **kwargs)

        return wrapper

    return decorator

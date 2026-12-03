"""Every staff power, named once, so a page asks for the one it needs.

The staff panel grew on a single check — ``is_staff`` — that answered three
different questions: may this account read the market data, moderate listings
and complaints, or create staff accounts? A page should ask for a power, not for
a flag. Staff accounts still hold all of them; the market data officer holds one.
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


def is_market_officer(user):
    """Whether this account is the third profile role.

    An officer is deliberately not a staff account: the staff flag would hand
    it every panel page, and the role exists to hold one of them.
    """

    profile = getattr(user, "profile", None)
    if profile is None:
        return False

    # Imported here so importing this module never forces the accounts app to
    # load before Django has finished building the app registry.
    from accounts.models import Profile

    return profile.role == Profile.Role.MARKET_OFFICER


def is_pricing_suspended(user):
    """Whether an investigation has taken this account's price access away."""

    profile = getattr(user, "profile", None)
    return bool(profile and profile.pricing_suspended_at)


def has_capability(user, capability):
    """Whether ``user`` holds one named power."""

    if capability not in CAPABILITIES:
        raise ValueError(f"Unknown capability {capability!r}.")
    if not user.is_authenticated:
        return False
    # Checked before the role branch so the suspension covers a staff account
    # and a market data officer alike; it takes only this power, never the rest.
    if capability == MANAGE_MARKET_DATA and is_pricing_suspended(user):
        return False
    if is_market_officer(user):
        return capability == MANAGE_MARKET_DATA
    if capability == CREATE_STAFF:
        # Only a super-administrator adds staff, so the person already trusted
        # with every account cannot hand the power to somebody unvetted.
        return bool(user.is_superuser)
    return bool(user.is_staff)


def capability_required(capability):
    """Reach a staff page only with the power it asks for.

    An anonymous visitor, and a signed-in buyer or farmer, still go to the admin
    login exactly as before: they never see this panel. A privileged account —
    a staff account or an officer — that lacks this specific power is refused
    with a 403 instead of being sent round the login it already passed.
    """

    def decorator(view):
        guarded = staff_member_required(view)

        @wraps(view)
        def wrapper(request, *args, **kwargs):
            user = request.user
            if not user.is_authenticated:
                return guarded(request, *args, **kwargs)
            if not (user.is_staff or is_market_officer(user)):
                # A signed-in buyer or farmer is not a guest who mistyped a
                # password: refusing here answers 403 instead of sending
                # them round the admin login they cannot use.
                raise PermissionDenied(
                    "This account does not have access to this page."
                )
            if not has_capability(user, capability):
                raise PermissionDenied(
                    "This account does not have access to this page."
                )
            return view(request, *args, **kwargs)

        return wrapper

    return decorator


def can_edit_translations(user):
    """Rosetta's gate: a staff account, and nobody else, edits the catalog.

    A native speaker given a staff account fixes the Filipino wording in the
    browser; the translator group allauth's default asks for does not exist
    here, and a bare ``is_staff`` would exclude the staff accounts that do.
    """

    return bool(user.is_authenticated and user.is_staff)

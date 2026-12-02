"""Deleting an account without destroying the deal it took part in.

Orders, offers and reviews point at the account with ``PROTECT`` or keep it as
evidence of a transaction, so the row has to survive. What goes is the person:
the handle, email, names, photos and profile details, while the anonymous row
keeps the deals readable and the marketplace honest.

The listings are archived rather than deleted: a buyer following an old link
must not land on a dead shopfront, and the farmer's own history stops pricing
rows from pointing at nothing.
"""

from django.db import transaction
from django.utils import timezone


def deleted_username(user):
    """A handle nobody else holds, derived from the row's own id."""

    # ``request.user`` is a lazy object in a view, so the model comes from the
    # user model rather than from the instance's type.
    from django.contrib.auth import get_user_model

    candidate = f"deleted-{user.pk}"
    taken = (
        get_user_model()
        .objects.filter(username__iexact=candidate)
        .exclude(pk=user.pk)
        .exists()
    )
    if taken:
        candidate = f"{candidate}-{timezone.now():%H%M%S}"
    return candidate


def anonymize_account(user):
    """Replace the account with an anonymous row. Returns whether it changed.

    Running it twice is a no-op: the profile's ``deleted_at`` is the marker, so
    a retried request cannot rename the row again or clear something that a
    second pass would not have owned.
    """

    from listings.models import Listing
    from notifications.models import Notification, NotificationDelivery

    profile = user.profile
    if profile.deleted_at:
        return False

    now = timezone.now()
    with transaction.atomic():
        # Photos are files, not rows: clearing the field alone would leave the
        # upload in storage forever.
        for field in ("avatar", "cover"):
            image = getattr(profile, field)
            if image:
                image.delete(save=False)

        profile.display_name = ""
        profile.phone = ""
        profile.location = ""
        profile.barangay = ""
        profile.farm_name = ""
        profile.farm_size = None
        profile.preferred_market = None
        profile.avatar = ""
        profile.cover = ""
        profile.show_google_avatar = False
        profile.email_notifications = False
        profile.sms_notifications = False
        profile.deleted_at = now
        profile.save()

        user.email = f"deleted-{user.pk}@invalid"
        user.username = deleted_username(user)
        user.first_name = ""
        user.last_name = ""
        user.is_active = False
        user.set_unusable_password()
        user.save()

        # Sign-in artefacts hold addresses and provider tokens, and the handle
        # trail holds handles the person used. None of that is needed to read
        # a deal.
        user.socialaccount_set.all().delete()
        user.emailaddress_set.all().delete()
        user.username_history.all().delete()

        # A notification carries the person's name and a message preview.
        NotificationDelivery.objects.filter(
            notification__recipient=user
        ).delete()
        Notification.objects.filter(recipient=user).delete()

        Listing.objects.filter(farmer=user).exclude(
            status=Listing.Status.ARCHIVED
        ).update(status=Listing.Status.ARCHIVED)

    return True

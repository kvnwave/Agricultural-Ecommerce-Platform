import logging

from django.contrib.auth.signals import user_logged_in, user_login_failed
from django.db import transaction
from django.db.models.signals import post_delete, post_save
from django.dispatch import receiver

from . import lockout
from .models import Profile, User

security_logger = logging.getLogger("security")


@receiver(post_save, sender=User)
def create_user_profile(sender, instance, created, **kwargs):
    """Every user needs a profile; doing it here covers email signup, social
    signup, admin-created users, and tests without repeating the logic.
    """

    if created:
        Profile.objects.get_or_create(user=instance)


@receiver(user_login_failed)
def log_failed_login(sender, credentials, request=None, **kwargs):
    """Record a failed sign-in for the security log.

    Only the socket address is written: ``credentials`` holds the submitted
    password and the address the attacker guessed, and neither belongs in a
    log. allauth's own rate limits cover the per-account side.
    """

    address = "unknown"
    if request is not None:
        address = request.META.get("REMOTE_ADDR") or "unknown"
    security_logger.warning("login failed ip=%s", address)


@receiver(user_logged_in)
def reset_failed_logins(sender, request, user, **kwargs):
    """Log a successful sign-in and clear the count, and any expired lockout.

    The log carries the user id and the address only: the email and username
    identify the account just as well and do not belong in a log.
    """

    address = "unknown"
    if request is not None:
        address = request.META.get("REMOTE_ADDR") or "unknown"
    security_logger.info("login succeeded user=%s ip=%s", user.pk, address)
    lockout.clear(user)


@receiver(post_delete, sender=Profile)
def delete_profile_avatar_file(sender, instance, **kwargs):
    """Remove the stored avatar and cover after the profile row is gone.

    Deleting a user cascades to the profile, so this also covers account
    deletion. Running on commit means a rolled-back delete keeps the file.
    """

    for field in (instance.avatar, instance.cover):
        name = field.name
        if not name:
            continue
        storage = field.storage
        transaction.on_commit(
            lambda name=name, storage=storage: storage.delete(name),
            robust=True,
        )

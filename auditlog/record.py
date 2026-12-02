"""One way to write the staff audit log."""

from .models import AuditEntry


def record(
    actor,
    action,
    subject_label,
    target=None,
    target_listing=None,
    source="",
    detail="",
):
    """Write one entry, snapshotting the actor's name and the source.

    Every staff mutation calls this after its own save, so the log stays a
    record of what happened rather than a second place where a mutation can
    fail. The model refuses updates and deletes.
    """

    actor_label = ""
    if actor is not None:
        profile = getattr(actor, "profile", None)
        actor_label = getattr(profile, "public_name", "") or actor.username
    return AuditEntry.objects.create(
        actor=actor,
        actor_label=(actor_label or "")[:100],
        action=action,
        subject_label=(subject_label or "")[:200],
        target=target,
        target_listing=target_listing,
        source=(source or "")[:40],
        detail=(detail or "")[:2000],
    )

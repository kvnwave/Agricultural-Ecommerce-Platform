"""One way to write the staff audit log.

Every staff mutation calls :func:`record_staff_action` after its own save, so
the log stays a record of what happened rather than a second place where a
mutation can fail. The model refuses updates and deletes.
"""

from .models import AuditEntry


def record_staff_action(actor, action, target_label, detail=""):
    return AuditEntry.objects.create(
        actor=actor,
        action=action,
        target_label=(target_label or "")[:200],
        detail=(detail or "")[:2000],
    )

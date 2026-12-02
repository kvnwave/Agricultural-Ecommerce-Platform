"""One way to write the staff audit log.

Every staff mutation calls :func:`record_staff_action` after its own save, so
the log stays a record of what happened rather than a second place where a
mutation can fail. The entry itself lives in the auditlog app, and the model
refuses updates and deletes.
"""

from auditlog.models import AuditEntry
from auditlog.record import record

# The panel page each action comes from, so a row can be traced back.
SOURCE_BY_ACTION = {
    AuditEntry.Action.REPORT_RESOLVED: "reports",
    AuditEntry.Action.REPORT_DISMISSED: "reports",
    AuditEntry.Action.ACCOUNT_SUSPENDED: "users",
    AuditEntry.Action.ACCOUNT_RESTORED: "users",
    AuditEntry.Action.ROLE_CHANGED: "users",
    AuditEntry.Action.STAFF_CREATED: "users",
    AuditEntry.Action.PRICE_FLAGGED: "monitor",
    AuditEntry.Action.PRICE_FLAG_CLEARED: "flags",
    AuditEntry.Action.PRICE_FLAG_ACTIONED: "flags",
    AuditEntry.Action.PRICE_ACCESS_SUSPENDED: "users",
    AuditEntry.Action.PRICE_ACCESS_RESTORED: "users",
    AuditEntry.Action.OFFICER_GRANTED: "users",
    AuditEntry.Action.OFFICER_REVOKED: "users",
    AuditEntry.Action.ACCOUNT_UNLOCKED: "users",
    AuditEntry.Action.FARMER_REPORT_GENERATED: "users",
}


def record_staff_action(actor, action, target_label, detail=""):
    return record(
        actor,
        action,
        target_label,
        source=SOURCE_BY_ACTION.get(action, ""),
        detail=detail,
    )

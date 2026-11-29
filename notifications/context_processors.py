from .models import Notification


def unread_count(request):
    """One indexed count per page, only for signed-in visitors.

    Anonymous requests have no recipient row and must not query the table at
    all; the navigation hides the badge for them.
    """

    user = getattr(request, "user", None)
    if user is None or not user.is_authenticated:
        return {"unread_notifications_count": 0}
    return {
        "unread_notifications_count": Notification.objects.filter(
            recipient=user,
            read_at__isnull=True,
        ).count()
    }

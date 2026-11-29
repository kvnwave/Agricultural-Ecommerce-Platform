from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.shortcuts import render
from django.utils import timezone
from django.views.decorators.http import require_GET

from .models import Notification

NOTIFICATIONS_PER_PAGE = 24


@login_required
@require_GET
def notifications_view(request):
    queryset = Notification.objects.filter(
        recipient=request.user,
    ).select_related("actor__profile")
    page_obj = Paginator(queryset, NOTIFICATIONS_PER_PAGE).get_page(
        request.GET.get("page")
    )
    notifications = list(page_obj)

    # Match the chat thread: opening the page acknowledges what it shows.
    unread = [item.pk for item in notifications if item.read_at is None]
    if unread:
        read_at = timezone.now()
        Notification.objects.filter(
            pk__in=unread,
            recipient=request.user,
            read_at__isnull=True,
        ).update(read_at=read_at)
        for item in notifications:
            if item.pk in unread:
                item.read_at = read_at

    return render(
        request,
        "notifications/notifications.html",
        {"page_obj": page_obj, "notifications": notifications},
    )

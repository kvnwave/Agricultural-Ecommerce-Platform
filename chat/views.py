from itertools import chain

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db.models import Count, F, Q
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from accounts.models import Profile
from listings.models import Listing
from listings.views import PUBLIC_LISTING_STATUSES

from .models import Conversation

HISTORY_PAGE_SIZE = 50
# A reconnect asks for everything after the newest message it already has. The
# cap stops one long disconnect from returning an unbounded payload.
LIVE_CATCHUP_LIMIT = 200


def unread_count(read_field, other_party_field):
    """Count messages from the other party newer than this participant's read mark.

    A NULL read timestamp means "never opened", so it must count every message.
    ``created_at > NULL`` is NULL in SQL, hence the explicit isnull branch.
    """

    return Count(
        "messages",
        filter=Q(messages__sender=F(other_party_field))
        & (
            Q(**{f"{read_field}__isnull": True})
            | Q(messages__created_at__gt=F(read_field))
        ),
    )


@login_required
def inbox(request):
    as_buyer = (
        Conversation.objects.filter(buyer=request.user)
        .select_related("buyer__profile", "farmer__profile")
        .annotate(unread=unread_count("buyer_last_read_at", "farmer"))
    )
    as_farmer = (
        Conversation.objects.filter(farmer=request.user)
        .select_related("buyer__profile", "farmer__profile")
        .annotate(unread=unread_count("farmer_last_read_at", "buyer"))
    )

    # Two role-specific querysets merge in Python so the sort key can fall back
    # to created_at for a thread with no messages yet.
    conversations = list(chain(as_buyer, as_farmer))
    for conversation in conversations:
        conversation.other = conversation.other_party(request.user)
    conversations.sort(
        key=lambda c: c.last_message_at or c.created_at,
        reverse=True,
    )

    return render(request, "chat/inbox.html", {"conversations": conversations})


@login_required
@require_POST
def chat_start(request, listing_public_id):
    """Open (or reuse) the buyer's conversation about one public listing."""

    listing = get_object_or_404(
        Listing.objects.select_related("farmer"),
        public_id=listing_public_id,
        status__in=PUBLIC_LISTING_STATUSES,
    )
    if listing.farmer_id == request.user.pk:
        raise PermissionDenied("You cannot message yourself about your own listing.")
    if request.user.profile.role != Profile.Role.BUYER:
        raise PermissionDenied("Only buyer accounts can start a conversation.")

    conversation, _ = Conversation.objects.get_or_create(
        listing=listing,
        buyer=request.user,
        defaults={
            "farmer": listing.farmer,
            "listing_title": listing.title,
        },
    )
    return redirect("chat_thread", public_id=conversation.public_id)


@login_required
def chat_thread(request, public_id):
    conversation = get_object_or_404(
        Conversation.objects.select_related("buyer", "farmer", "listing"),
        public_id=public_id,
    )
    if not conversation.is_participant(request.user):
        # Same 404 as a missing thread so ids cannot be enumerated.
        raise Http404("Conversation not found.")

    # Fetch one extra row to know whether "load older" has anything to show.
    recent = list(
        conversation.messages.select_related("sender").order_by("-id")[
            : HISTORY_PAGE_SIZE + 1
        ]
    )
    has_more = len(recent) > HISTORY_PAGE_SIZE
    messages = list(reversed(recent[:HISTORY_PAGE_SIZE]))

    Conversation.objects.filter(pk=conversation.pk).update(
        **{conversation.read_field_for(request.user): timezone.now()}
    )

    return render(
        request,
        "chat/thread.html",
        {
            "conversation": conversation,
            "messages": messages,
            "other": conversation.other_party(request.user),
            "has_more": has_more,
            "chat_config": {
                "conversation_id": str(conversation.public_id),
                "user_id": request.user.pk,
                "history_url": reverse(
                    "chat_history", args=[conversation.public_id]
                ),
            },
        },
    )


@login_required
def chat_history(request, public_id):
    """Older or newer messages for the browser script. Does not mark as read."""

    conversation = get_object_or_404(Conversation, public_id=public_id)
    if not conversation.is_participant(request.user):
        raise Http404("Conversation not found.")

    before = request.GET.get("before")
    after = request.GET.get("after")
    if (before is None) == (after is None):
        return JsonResponse({"error": "bad cursor"}, status=400)
    try:
        cursor = int(before if before is not None else after)
    except (TypeError, ValueError):
        return JsonResponse({"error": "bad cursor"}, status=400)

    has_more = False
    if before is not None:
        rows = list(
            conversation.messages.filter(id__lt=cursor).order_by("-id")[
                : HISTORY_PAGE_SIZE + 1
            ]
        )
        has_more = len(rows) > HISTORY_PAGE_SIZE
        messages = list(reversed(rows[:HISTORY_PAGE_SIZE]))
    else:
        messages = list(
            conversation.messages.filter(id__gt=cursor).order_by("id")[
                :LIVE_CATCHUP_LIMIT
            ]
        )

    return JsonResponse(
        {
            "messages": [
                {
                    "id": message.id,
                    "sender_id": message.sender_id,
                    "body": message.body,
                    "created_at": message.created_at.isoformat(),
                }
                for message in messages
            ],
            "has_more": has_more,
        }
    )

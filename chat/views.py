import logging
from decimal import Decimal, InvalidOperation
from itertools import chain

from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer
from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Avg, Count, F, OuterRef, Q, Subquery
from django.http import Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_GET, require_POST

from accounts.models import Profile
from config.throttling import allow as allow_request
from listings.models import Listing
from listings.views import PUBLIC_LISTING_STATUSES
from orders.models import Order
from reviews.models import Review

from .forms import OfferForm
from .models import ContactEvent, Conversation, Message, Offer
from .notify import (
    notify_new_message,
    notify_new_offer,
    notify_offer_decision,
)

logger = logging.getLogger(__name__)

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


def inbox_order(conversation, viewer):
    """Bulk-order inquiries first for the farmer, then newest activity.

    Only the farmer's list is reordered. The buyer is not being asked to notice
    anything, while a farmer who may be looking at a pallet-sized order should
    see it before small talk. Recency still orders each group, and a thread
    with no message yet falls back to when it was opened.
    """

    listing = conversation.listing
    prioritized = (
        conversation.farmer_id == viewer.pk
        and listing is not None
        and listing.bulk_order
    )
    return (prioritized, conversation.last_message_at or conversation.created_at)


@login_required
def inbox(request):
    # One subquery pair carries the row's preview and its date, so the list
    # costs the same whether a thread holds one message or a thousand.
    newest = Message.objects.filter(conversation=OuterRef("pk")).order_by(
        "-id"
    )
    as_buyer = (
        Conversation.objects.filter(buyer=request.user)
        .select_related("buyer__profile", "farmer__profile", "listing")
        .prefetch_related("listing__images")
        .annotate(
            unread=unread_count("buyer_last_read_at", "farmer"),
            last_body=Subquery(newest.values("body")[:1]),
            last_at=Subquery(newest.values("created_at")[:1]),
        )
    )
    as_farmer = (
        Conversation.objects.filter(farmer=request.user)
        .select_related("buyer__profile", "farmer__profile", "listing")
        .prefetch_related("listing__images")
        .annotate(
            unread=unread_count("farmer_last_read_at", "buyer"),
            last_body=Subquery(newest.values("body")[:1]),
            last_at=Subquery(newest.values("created_at")[:1]),
        )
    )

    # Two role-specific querysets merge in Python so the sort key can fall back
    # to created_at for a thread with no messages yet.
    conversations = list(chain(as_buyer, as_farmer))
    for conversation in conversations:
        conversation.other = conversation.other_party(request.user)
    conversations.sort(
        key=lambda c: inbox_order(c, request.user),
        reverse=True,
    )

    return render(
        request,
        "chat/inbox.html",
        {
            "conversations": conversations,
            # The header counts threads with anything unread, not messages.
            "unread_chats": sum(1 for c in conversations if c.unread),
        },
    )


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

    with transaction.atomic():
        conversation, created = Conversation.objects.get_or_create(
            listing=listing,
            buyer=request.user,
            defaults={
                "farmer": listing.farmer,
                "listing_title": listing.title,
            },
        )
        if created:
            # One event per inquiry: reopening the same thread is not a new
            # contact. The row snapshots the ids, so deleting the listing
            # later cannot rewrite who was contacted about what.
            ContactEvent.objects.create(
                conversation=conversation,
                buyer=request.user,
                farmer=listing.farmer,
                listing=listing,
                listing_public_id=listing.public_id,
                listing_title=listing.title[:120],
            )
    thread_url = reverse("chat_thread", args=[conversation.public_id])
    if request.POST.get("intent") == "offer":
        # Opening the thread straight into the offer composer is the whole
        # difference between the Message and Offer buttons.
        return redirect(f"{thread_url}?offer=1")
    return redirect(thread_url)


def offer_panel_context(request, conversation, offers=None):
    """Everything `chat/_offer_panel.html` reads.

    Shared by the thread page and the panel fragment, so a refetched panel is
    byte-for-byte the state the full page would have rendered. The decline cap
    means a thread holds at most three offers, so one query covers the whole
    negotiation log and every panel counter.
    """

    if offers is None:
        offers = list(
            conversation.offers.select_related("decided_by").order_by(
                "-created_at", "-id"
            )[:10]
        )
    latest_offer = offers[0] if offers else None
    accepted_offer = next(
        (offer for offer in offers if offer.status == Offer.Status.ACCEPTED),
        None,
    )
    declined_count = sum(
        1 for offer in offers if offer.status == Offer.Status.DECLINED
    )
    # One review per side, unlocked by the accepted offer the panel is showing.
    my_review = None
    can_review = False
    accepted_order = None
    if accepted_offer is not None:
        my_review = accepted_offer.reviews.filter(
            reviewer=request.user
        ).first()
        can_review = my_review is None
        # An offer stored before quantities existed has no deal row; the panel
        # then has no deal to report on.
        accepted_order = getattr(accepted_offer, "order", None)

    return {
        "conversation": conversation,
        "offers": offers,
        "latest_offer": latest_offer,
        "accepted_offer": accepted_offer,
        "accepted_order": accepted_order,
        "declined_count": declined_count,
        "max_declines": Conversation.MAX_DECLINED_OFFERS,
        "can_offer": conversation.can_offer(request.user, offers=offers),
        "can_respond": bool(
            latest_offer
            and latest_offer.status == Offer.Status.PENDING
            and request.user.pk == conversation.farmer_id
        ),
        "my_review": my_review,
        "can_review": can_review,
        "other": conversation.other_party(request.user),
        "offer_low_margin": int((1 - Offer.LOW_OFFER_RATIO) * 100),
    }


@login_required
@require_GET
def chat_offer_panel(request, public_id):
    """The offer panel alone, for an open thread to refresh after a decision."""

    conversation = get_object_or_404(
        Conversation.objects.select_related("buyer", "farmer", "listing"),
        public_id=public_id,
    )
    if not conversation.is_participant(request.user):
        raise Http404("Conversation not found.")
    return render(
        request,
        "chat/_offer_panel.html",
        offer_panel_context(request, conversation),
    )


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

    panel = offer_panel_context(request, conversation)
    other = panel["other"]
    # The counterparty's standing in the role they are playing in this thread,
    # so a farmer's review of a buyer is visible to the next farmer.
    counterparty_role = (
        Review.Role.SELLER
        if other.pk == conversation.farmer_id
        else Review.Role.BUYER
    )
    counterparty_summary = Review.objects.filter(
        reviewee=other, role=counterparty_role
    ).aggregate(average=Avg("rating"), total=Count("id"))

    return render(
        request,
        "chat/thread.html",
        {
            **panel,
            # Not ``messages``: that name belongs to Django's flash messages,
            # which base.html renders. Shadowing it hid every redirect error
            # on the thread page, including the offer validation messages.
            "thread_messages": messages,
            "counterparty_rating": counterparty_summary["average"],
            "counterparty_review_count": counterparty_summary["total"],
            "counterparty_role": counterparty_role,
            "has_more": has_more,
            "chat_config": {
                "conversation_id": str(conversation.public_id),
                "user_id": request.user.pk,
                "history_url": reverse(
                    "chat_history", args=[conversation.public_id]
                ),
                # The panel is server-rendered; a decision message tells the
                # open thread to refetch this instead of guessing the new state.
                "offer_panel_url": reverse(
                    "chat_offer_panel", args=[conversation.public_id]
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


def offer_blocked_message(conversation, offers):
    """Explain why the buyer cannot send another offer right now."""

    statuses = [offer.status for offer in offers]
    if Offer.Status.ACCEPTED in statuses:
        return "You already agreed on a price in this conversation."
    if Offer.Status.PENDING in statuses:
        return "Wait for the seller to respond to your current offer."
    if statuses.count(Offer.Status.DECLINED) >= conversation.MAX_DECLINED_OFFERS:
        return (
            f"The seller declined {conversation.MAX_DECLINED_OFFERS} offers. "
            "You can keep messaging, but no more offers."
        )
    return "This listing is not accepting offers."


def offer_decision_body(offer, accepted):
    """The chat message that records a decision in the transcript.

    The asking-price percentage is part of the log for both outcomes, so the
    thread shows what the agreed or refused price was compared with.
    """

    price = f"₱{offer.unit_price:.2f} / {offer.unit}"
    if offer.total is not None:
        price = f"{price} for {offer.quantity_text} {offer.unit} (₱{offer.total:.2f})"
    if accepted:
        body = f"Offer accepted: {price} is the agreed price."
    else:
        body = f"Offer declined: {price}."
    if offer.listing_price is not None and offer.price_percent is not None:
        body = f"{body} It was {offer.price_percent}% of the asking price."
    return body


def broadcast_message(conversation_pk, message, *, kind=None):
    """Push a decision message to open sockets; never fail the farmer's action.

    The chat consumer uses the same ``{type: "message"}`` frame, so an open
    thread shows the accepted or declined offer without a reload. ``kind`` marks
    the frame as an offer decision, which tells the client to refetch the
    server-rendered offer panel instead of leaving it on "waiting". A channel
    layer outage must not undo the decision that was already saved.
    """

    layer = get_channel_layer()
    if layer is None:
        return
    payload = {
        "type": "message",
        "id": message.id,
        "sender_id": message.sender_id,
        "body": message.body,
        "created_at": message.created_at.isoformat(),
    }
    if kind:
        payload["kind"] = kind
    try:
        async_to_sync(layer.group_send)(
            f"chat_{conversation_pk}",
            {"type": "chat.message", "payload": payload},
        )
    except Exception:
        logger.exception("Could not broadcast chat message %s", message.pk)


def broadcast_offer_update(conversation_pk):
    """Ask an open thread to refetch the offer panel; never fail the action.

    Sending an offer appends no chat message, so there is no body to push. The
    frame only says "the panel changed"; the client fetches the fragment, which
    is the only place that knows the new state (pending offer, decline counter).
    """

    layer = get_channel_layer()
    if layer is None:
        return
    try:
        async_to_sync(layer.group_send)(
            f"chat_{conversation_pk}",
            {"type": "chat.message", "payload": {"type": "offer"}},
        )
    except Exception:
        logger.exception("Could not broadcast offer update for %s", conversation_pk)


@login_required
@require_POST
def chat_offer_create(request, public_id):
    """Send the buyer's per-unit price proposal on this conversation."""

    conversation = get_object_or_404(
        Conversation.objects.select_related("listing", "farmer"),
        public_id=public_id,
    )
    # Non-buyers get the same 404 as a stranger so ids cannot be enumerated.
    if request.user.pk != conversation.buyer_id:
        raise Http404("Conversation not found.")

    limit, window = settings.OFFER_RATE
    if not allow_request(
        "chat-offer",
        request.user.pk,
        limit=limit,
        window=window,
    ):
        response = HttpResponse("Too many offers. Try again later.", status=429)
        response["Retry-After"] = str(window)
        return response

    thread_url = reverse("chat_thread", args=[conversation.public_id])
    form = OfferForm(request.POST)
    if not form.is_valid():
        messages.error(
            request,
            "Enter how much you want and the price per unit, at least ₱0.01.",
        )
        return redirect(f"{thread_url}?offer=1")

    with transaction.atomic():
        # Lock the thread so a double submit cannot create two pending offers
        # or slip past the decline cap. No select_related: ``listing`` is
        # nullable, so joining it here would be an outer join, and Postgres
        # refuses FOR UPDATE on the nullable side of one. The related rows are
        # read lazily instead, and SQLite (development, tests) has no FOR
        # UPDATE to catch the mistake.
        locked = Conversation.objects.select_for_update().get(pk=conversation.pk)
        offers = list(locked.offers.all())
        if not locked.can_offer(request.user, offers=offers):
            messages.error(request, offer_blocked_message(locked, offers))
            return redirect(thread_url)

        listing = locked.listing
        offer = Offer.objects.create(
            conversation=locked,
            buyer=request.user,
            unit_price=form.cleaned_data["unit_price"],
            unit=listing.unit,
            quantity=form.cleaned_data["quantity"],
            # Free listings have no asking price to compare against.
            listing_price=None if listing.is_free else listing.price,
        )
        transaction.on_commit(lambda: notify_new_offer(offer.pk))

    # The seller's open thread must see the new offer without a reload.
    broadcast_offer_update(conversation.pk)

    messages.success(request, "Your offer was sent to the seller.")
    return redirect(thread_url)


@login_required
@require_POST
def chat_offer_respond(request, public_id, offer_public_id):
    """Accept or decline the buyer's pending offer. The farmer only."""

    conversation = get_object_or_404(
        Conversation.objects.select_related("listing", "buyer"),
        public_id=public_id,
    )
    if request.user.pk != conversation.farmer_id:
        raise Http404("Conversation not found.")

    thread_url = reverse("chat_thread", args=[conversation.public_id])
    # The decision can also be made from the activity log, which asks to come
    # back to the log rather than open the thread it already shows.
    back = thread_url
    if request.POST.get("next") == "log":
        back = f"{reverse('notifications')}?tab=deals"
    action = request.POST.get("action")
    if action not in {"accept", "decline"}:
        messages.error(request, "Choose whether to accept or decline the offer.")
        return redirect(back)

    accepted = action == "accept"
    with transaction.atomic():
        # The lock covers the thread row only, for the same reason as the
        # offer create above: a nullable ``listing`` join cannot be locked.
        locked = Conversation.objects.select_for_update().get(pk=conversation.pk)
        offer = locked.offers.filter(
            public_id=offer_public_id,
            status=Offer.Status.PENDING,
        ).first()
        if offer is None:
            # A second click, a stale page, or someone else's offer id.
            messages.error(request, "That offer is no longer pending.")
            return redirect(back)

        offer.status = (
            Offer.Status.ACCEPTED if accepted else Offer.Status.DECLINED
        )
        offer.decided_at = timezone.now()
        offer.decided_by = request.user
        offer.save(update_fields=["status", "decided_at", "decided_by"])

        stock_note = ""
        if accepted:
            # The accepted offer is the deal. Attach the locked thread so the
            # order snapshots the row this transaction is holding, and a
            # replayed accept finds the order it already created.
            offer.conversation = locked
            Order.record(offer)
            # The deal spends the produce. The listing row is locked so two
            # threads cannot both sell the last unit, and the deduction lands
            # in the same transaction as the order. An offer above the
            # published stock clamps at zero rather than going negative.
            listing = (
                Listing.objects.select_for_update()
                .filter(pk=locked.listing_id)
                .first()
            )
            if listing is not None and offer.quantity is not None:
                remaining = listing.stock_quantity - offer.quantity
                if remaining <= 0:
                    Listing.objects.filter(pk=listing.pk).mark_sold_out()
                    stock_note = "\n\nThe listing is now sold out."
                else:
                    Listing.objects.filter(pk=listing.pk).update(
                        stock_quantity=remaining,
                        updated_at=timezone.now(),
                    )
                    stock_note = (
                        f"\n\n{remaining.normalize():f} {listing.unit}"
                        " left in stock."
                    )

        # Recording the decision as a message reuses the chat notification,
        # email outbox, and live socket instead of adding a second pipeline.
        message = Message.objects.create(
            conversation=locked,
            sender=request.user,
            body=offer_decision_body(offer, accepted) + stock_note,
        )
        Conversation.objects.filter(pk=locked.pk).update(
            last_message_at=message.created_at,
            farmer_last_read_at=message.created_at,
        )
        # Read the decline count back from the locked row so the confirmation
        # matches the panel: the decline that uses the last slot leaves the
        # buyer no further offer to send.
        declines_used = locked.offers.filter(
            status=Offer.Status.DECLINED
        ).count()
        transaction.on_commit(
            lambda: notify_new_message(message.pk)
        )
        # The buyer's log gets its own row for the decision, not only the chat
        # message that repeats it.
        transaction.on_commit(lambda: notify_offer_decision(offer.pk))

    broadcast_message(conversation.pk, message, kind="offer")

    if accepted:
        agreed = f"₱{offer.unit_price:.2f} / {offer.unit}"
        if offer.total is not None:
            agreed = f"{agreed} for {offer.quantity_text} {offer.unit}"
        messages.success(
            request,
            f"Offer accepted. The agreed price is {agreed}.",
        )
    elif declines_used >= conversation.MAX_DECLINED_OFFERS:
        messages.info(
            request,
            "Offer declined. That was the buyer's last offer in this "
            "conversation.",
        )
    else:
        messages.info(request, "Offer declined. The buyer can send another one.")
    return redirect(back)


@login_required
@require_POST
def chat_offer_stock(request, public_id, offer_public_id):
    """Raise the published stock from the over-stock warning. Farmer only.

    Accepting an offer above stock is allowed, so this is the farmer's other
    answer to the warning: publish enough stock to cover the order first.
    """

    conversation = get_object_or_404(
        Conversation.objects.select_related("listing"),
        public_id=public_id,
    )
    if request.user.pk != conversation.farmer_id:
        raise Http404("Conversation not found.")

    thread_url = reverse("chat_thread", args=[conversation.public_id])
    listing = conversation.listing
    if listing is None:
        messages.error(
            request,
            "This listing was deleted, so its stock cannot change.",
        )
        return redirect(thread_url)

    offer = conversation.offers.filter(public_id=offer_public_id).first()
    if offer is None:
        raise Http404("Offer not found.")

    raw = (request.POST.get("stock_quantity") or "").strip()
    try:
        stock = Decimal(raw).quantize(Decimal("0.01"))
    except (InvalidOperation, ValueError):
        stock = None
    # An active listing must hold stock, so zero belongs to the listing's
    # sold-out action rather than this field.
    if stock is None or stock <= 0 or stock >= Decimal("100000000"):
        messages.error(
            request,
            "Enter the available stock above zero. To stop selling, mark the "
            "listing sold out from its edit page.",
        )
        return redirect(thread_url)

    with transaction.atomic():
        locked = Listing.objects.select_for_update().get(pk=listing.pk)
        locked.stock_quantity = stock
        fields = ["stock_quantity", "updated_at"]
        # Restocking a sold-out listing also reopens it, keeping the stock and
        # status constraints satisfied in one write.
        if locked.status == Listing.Status.SOLD_OUT:
            locked.status = Listing.Status.ACTIVE
            locked.sold_out_at = None
            locked.status_note = ""
            fields += ["status", "sold_out_at", "status_note"]
        locked.save(update_fields=fields)

    messages.success(
        request,
        f"Stock updated to {stock.normalize():f} {listing.unit}.",
    )
    return redirect(thread_url)

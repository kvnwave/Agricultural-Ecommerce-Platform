"""Notification creation and the email outbox.

The chat consumer calls :func:`notify_new_message` from
``transaction.on_commit``. That function only writes rows: sending email inside
the WebSocket path would delay the sender's own message by a slow SMTP
handshake. The ``send_notification_emails`` management command drains the
outbox instead, records failures, and retries with a backoff.
"""

from datetime import timedelta

from django.conf import settings
from django.contrib.sites.models import Site
from django.core.mail import EmailMultiAlternatives
from django.db import IntegrityError, connections, transaction
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils import timezone, translation
from django.utils.formats import date_format

from .models import Notification, NotificationDelivery


# A conversation sends at most one email per window. In-app notifications stay
# one per message; only the email is coalesced.
EMAIL_COALESCE_WINDOW = timedelta(minutes=10)
PREVIEW_LENGTH = 140
MAX_DELIVERY_ATTEMPTS = 3
EMAIL_TEMPLATE = "notifications/email/new_message.txt"
OFFER_EMAIL_TEMPLATE = "notifications/email/new_offer.txt"
EXPIRY_EMAIL_TEMPLATE = "notifications/email/listing_expiring.txt"
PRICE_CHANGE_EMAIL_TEMPLATE = "notifications/email/price_change.txt"
SAVED_SEARCH_EMAIL_TEMPLATE = "notifications/email/saved_search.txt"
# A kind without a template of its own renders through this one, which shows
# the row's title, body and link. One pair instead of a pair per kind.
EVENT_EMAIL_TEMPLATE = "notifications/email/event.txt"


def send_mail(
    *,
    subject,
    message,
    html_message,
    from_email,
    recipient_list,
    fail_silently=False,
):
    """Send one message with its text and HTML parts together.

    Named after Django's helper because the delivery tests patch this name; the
    difference is the HTML alternative that every message now carries.
    """

    email = EmailMultiAlternatives(subject, message, from_email, recipient_list)
    email.attach_alternative(html_message, "text/html")
    email.send(fail_silently=fail_silently)


def preview(body):
    """Collapse a message into one short line for the card and email."""

    text = " ".join((body or "").split())
    if len(text) <= PREVIEW_LENGTH:
        return text
    return f"{text[: PREVIEW_LENGTH - 1].rstrip()}…"


def absolute_url(path):
    """Build an absolute URL without a request, for queued email.

    allauth already requires the production Site row, so reusing it keeps one
    source of truth for the public host. The fallback only matters in a fresh
    database where no Site row has been created yet.
    """

    try:
        domain = Site.objects.get_current().domain
    except Site.DoesNotExist:
        domain = "localhost:8000"
    scheme = "http" if settings.DEBUG else "https"
    return f"{scheme}://{domain}{path}"


def email_is_recent(dedupe_key):
    cutoff = timezone.now() - EMAIL_COALESCE_WINDOW
    return NotificationDelivery.objects.filter(
        channel=NotificationDelivery.Channel.EMAIL,
        dedupe_key=dedupe_key,
        status__in=[
            NotificationDelivery.Status.PENDING,
            NotificationDelivery.Status.SENT,
        ],
        created_at__gte=cutoff,
    ).exists()


def _lock_conversation(conversation):
    """Serialize the coalescing decision for one thread where the DB can.

    SQLite has no row locks, so the tests only prove the behaviour stays the
    same; Postgres serializes the recent-email check and the insert here, which
    is what makes "one email per conversation per 10 minutes" hold under two
    near-simultaneous messages.
    """

    connection = connections[conversation._state.db]
    if not connection.features.has_select_for_update:
        return
    type(conversation).objects.using(connection.alias).select_for_update().only(
        "pk"
    ).get(pk=conversation.pk)


def notify_new_message(message_id):
    """Create the recipient's in-app notification and queue any email."""

    # Imported inside the function so importing chat never forces this app's
    # models to load before Django has finished setting up the app registry.
    from chat.models import Message

    try:
        message = Message.objects.select_related(
            "conversation__buyer__profile",
            "conversation__farmer__profile",
            "conversation__listing",
        ).get(pk=message_id)
    except Message.DoesNotExist:
        return None

    conversation = message.conversation
    sender = message.sender
    recipient = conversation.other_party(sender)
    if (
        recipient is None
        or recipient.pk == sender.pk
        or not recipient.is_active
    ):
        return None

    sender_name = sender.profile.public_name
    title = f"New message from {sender_name}"
    if conversation.listing_title:
        title = f"{title} about {conversation.listing_title}"
    # A listing that accepts bulk orders makes this inquiry potentially a large
    # transaction, so the farmer sees that in the bell list and the email
    # before opening the thread. The listing may already be gone (SET_NULL),
    # in which case the plain title stands.
    if conversation.listing is not None and conversation.listing.bulk_order:
        title = f"Bulk order inquiry: {title}"
    title = title[: Notification._meta.get_field("title").max_length]

    with transaction.atomic():
        _lock_conversation(conversation)
        notification = Notification.objects.create(
            recipient=recipient,
            actor=sender,
            kind=Notification.Kind.MESSAGE,
            conversation=conversation,
            listing=conversation.listing,
            title=title,
            body=preview(message.body),
            url=reverse("chat_thread", args=[conversation.public_id]),
        )
        queue_email(notification, f"chat:{conversation.pk}")
    return notification


def notify_new_offer(offer_id):
    """Tell the seller a buyer proposed a price, with any fraud caution.

    The caution is part of the notification body, so it reaches the farmer in
    the bell list and the queued email before they open the thread. The offer
    is only a proposal: nothing about the listing changes until it is accepted.
    """

    from chat.models import Offer

    try:
        offer = Offer.objects.select_related(
            "buyer__profile",
            "conversation__buyer__profile",
            "conversation__farmer",
            "conversation__listing",
        ).get(pk=offer_id)
    except Offer.DoesNotExist:
        return None

    conversation = offer.conversation
    recipient = conversation.farmer
    if recipient is None or not recipient.is_active:
        return None

    buyer_name = offer.buyer.profile.public_name
    title = f"New offer from {buyer_name}"
    if conversation.listing_title:
        title = f"{title} about {conversation.listing_title}"
    title = title[: Notification._meta.get_field("title").max_length]

    body = f"₱{offer.unit_price:.2f} / {offer.unit}"
    if offer.total is not None:
        body = f"{body} for {offer.quantity_text} {offer.unit} (₱{offer.total:.2f})"
    if offer.is_low_offer:
        body = (
            f"{body} — {offer.price_percent}% of your "
            f"₱{offer.listing_price:.2f} asking price. "
            "Offered price extremely low, kindly consider your next action."
        )
    body = body[: Notification._meta.get_field("body").max_length]

    with transaction.atomic():
        _lock_conversation(conversation)
        notification = Notification.objects.create(
            recipient=recipient,
            actor=offer.buyer,
            kind=Notification.Kind.OFFER,
            conversation=conversation,
            listing=conversation.listing,
            title=title,
            body=body,
            url=reverse("chat_thread", args=[conversation.public_id]),
        )
        queue_email(notification, f"offer:{conversation.pk}")
    return notification


def notify_offer_decision(offer_id):
    """Tell the buyer what the seller decided about their offer.

    The decision is also written into the thread as a message, and that
    message's notification queues the email, so this row is in-app only: a
    second email would repeat the same news in the same minute. The offer row
    is attached so the buyer's log can show the amount and the listing.
    """

    from chat.models import Offer

    try:
        offer = Offer.objects.select_related(
            "buyer__profile",
            "conversation__farmer__profile",
            "conversation__listing",
        ).get(pk=offer_id)
    except Offer.DoesNotExist:
        return None
    if offer.status not in (Offer.Status.ACCEPTED, Offer.Status.DECLINED):
        return None

    conversation = offer.conversation
    recipient = offer.buyer
    if recipient is None or not recipient.is_active:
        return None

    accepted = offer.status == Offer.Status.ACCEPTED
    seller_name = conversation.farmer.profile.public_name
    title = (
        f"{seller_name} accepted your offer"
        if accepted
        else f"{seller_name} declined your offer"
    )
    if conversation.listing_title:
        title = f"{title} for {conversation.listing_title}"
    title = title[: Notification._meta.get_field("title").max_length]

    agreed = f"₱{offer.unit_price:.2f} / {offer.unit}"
    if offer.total is not None:
        agreed = f"{agreed} for {offer.quantity_text} {offer.unit} (₱{offer.total:.2f})"
    body = f"{agreed}. The deal is in your orders."
    if not accepted:
        body = f"{agreed}. You can send another offer from the thread."
    body = body[: Notification._meta.get_field("body").max_length]

    with transaction.atomic():
        return Notification.objects.create(
            recipient=recipient,
            actor=conversation.farmer,
            kind=(
                Notification.Kind.OFFER_ACCEPTED
                if accepted
                else Notification.Kind.OFFER_DECLINED
            ),
            conversation=conversation,
            listing=conversation.listing,
            offer=offer,
            title=title,
            body=body,
            url=reverse("chat_thread", args=[conversation.public_id]),
        )


def notify_review_received(review_id):
    """Tell the rated side that a review was left about them.

    Without this row a review was silent: the seller learned about it only by
    opening their own profile. The row links to the Reviews tab, the one page
    that shows it.
    """

    from reviews.models import Review

    try:
        review = Review.objects.select_related(
            "reviewer__profile", "reviewee__profile"
        ).get(pk=review_id)
    except Review.DoesNotExist:
        return None

    recipient = review.reviewee
    if recipient is None or not recipient.is_active:
        return None

    reviewer_name = review.reviewer.profile.public_name
    title = f"{reviewer_name} rated you {review.rating} out of 5"
    title = title[: Notification._meta.get_field("title").max_length]
    body = preview(review.body) if review.body else "Open your reviews to read it."
    body = body[: Notification._meta.get_field("body").max_length]

    with transaction.atomic():
        notification = Notification.objects.create(
            recipient=recipient,
            actor=review.reviewer,
            kind=Notification.Kind.REVIEW_RECEIVED,
            title=title,
            body=body,
            url=f"{reverse('profile')}?tab=reviews",
        )
        queue_email(notification, f"review:{review.pk}")
    return notification


def notify_listing_restocked(listing_id, since=None):
    """Tell the people who saved a listing that it is on the market again.

    Only someone who already saved the listing is told: a stranger already
    hears about it through their saved searches. The owner is skipped, and
    ``since`` — the moment it sold out, read before the restore clears it —
    keeps one restock to one notice per saver.
    """

    from listings.models import Listing, ListingLike

    try:
        listing = Listing.objects.select_related("category", "farmer").get(
            pk=listing_id
        )
    except Listing.DoesNotExist:
        return []
    if (
        listing.status != Listing.Status.ACTIVE
        or not listing.farmer.is_active
    ):
        return []

    price = "Free" if listing.is_free else f"₱{listing.price:.2f} / {listing.unit}"
    stock = f"{listing.stock_quantity.normalize():f}"
    title = f"“{listing.title}” is back on the market"
    title = title[: Notification._meta.get_field("title").max_length]
    body = f"{listing.category.name} · {price} · {stock} {listing.unit} in stock"
    body = body[: Notification._meta.get_field("body").max_length]
    url = reverse("listing_detail", args=[listing.public_id])
    moment = since or listing.updated_at

    created = []
    likers = (
        ListingLike.objects.filter(listing=listing, user__is_active=True)
        .exclude(user_id=listing.farmer_id)
        .values_list("user_id", flat=True)
    )
    for user_id in likers:
        with transaction.atomic():
            if Notification.objects.filter(
                recipient_id=user_id,
                listing=listing,
                kind=Notification.Kind.LISTING_RESTOCKED,
                created_at__gte=moment,
            ).exists():
                continue
            notification = Notification.objects.create(
                recipient_id=user_id,
                kind=Notification.Kind.LISTING_RESTOCKED,
                listing=listing,
                title=title,
                body=body,
                url=url,
            )
            queue_email(
                notification,
                f"restock:{listing.pk}:{moment.date().isoformat()}",
            )
        created.append(notification)
    return created


def notify_listing_expiring(listing_id):
    """Warn the owner that an idle listing will soon leave the market.

    The daily sweep calls this while the listing is still listed. One
    reminder per idle stretch: the sweep runs again tomorrow, and saving the
    listing (or restoring it from the dashboard) starts a fresh warning.
    """

    from listings.models import Listing

    with transaction.atomic():
        try:
            listing = (
                Listing.objects.select_for_update()
                .select_related("farmer__profile")
                .get(pk=listing_id)
            )
        except Listing.DoesNotExist:
            return None

        recipient = listing.farmer
        if recipient is None or not recipient.is_active:
            return None

        # A reminder older than the listing's last activity is stale: the
        # owner has saved the listing since, so the idle stretch is new.
        already_sent = Notification.objects.filter(
            recipient=recipient,
            listing=listing,
            kind=Notification.Kind.LISTING_EXPIRY,
            created_at__gte=listing.updated_at,
        ).exists()
        if already_sent:
            return None

        expires_on = (
            listing.updated_at + timedelta(days=settings.LISTING_EXPIRY_DAYS)
        ).date()
        title = f"Your listing “{listing.title}” expires soon"
        title = title[: Notification._meta.get_field("title").max_length]
        body = (
            "It has not been updated for a while, so it will leave the "
            f"market on {date_format(expires_on, 'M j')}. Edit it to keep "
            "it listed."
        )
        notification = Notification.objects.create(
            recipient=recipient,
            kind=Notification.Kind.LISTING_EXPIRY,
            listing=listing,
            title=title,
            body=body[: Notification._meta.get_field("body").max_length],
            url=reverse("my_listings"),
        )
        queue_email(
            notification,
            f"listing-expiry:{listing.pk}:{listing.updated_at.date()}",
        )
    return notification


def price_movement(category_id, unit, trading_date):
    """The day's row and the one before it, only when the median moved.

    A commodity with no earlier day has nothing to compare against, and an
    unchanged median is not a price change, so both return None. Imported here
    so loading this module never forces the pricing app to load first.
    """

    from pricing.models import ReferencePrice

    latest = (
        ReferencePrice.objects.filter(
            category_id=category_id,
            unit=unit,
            trading_date=trading_date,
        )
        .select_related("category")
        .first()
    )
    if latest is None:
        return None
    previous = (
        ReferencePrice.objects.filter(
            category_id=category_id,
            unit=unit,
            trading_date__lt=latest.trading_date,
        )
        .order_by("-trading_date", "-id")
        .first()
    )
    # Compare the immediately preceding trading day only. A gap means the
    # previous snapshot was not written; announcing a move against a week-old
    # row would be a false notice, so it is reported as no movement instead.
    if (
        previous is None
        or previous.trading_date != latest.trading_date - timedelta(days=1)
        or previous.median == latest.median
    ):
        return None
    return latest, previous


def notify_price_change(category_id, unit, trading_date):
    """Tell every farmer selling that commodity that its median moved.

    Only an active, paid listing is on the market, so a farmer with nothing
    but free rows has no price to watch. One notice per farmer per commodity
    per day: the URL names the trading day, so a second run, or a backfill of
    a day already announced, finds the first row and writes nothing.
    """

    from listings.models import Listing

    movement = price_movement(category_id, unit, trading_date)
    if movement is None:
        return []
    latest, previous = movement

    day = latest.trading_date.isoformat()
    url = (
        f"{reverse('reference_history')}"
        f"?category={latest.category.slug}&unit={latest.unit}"
        f"&from={day}&to={day}"
    )
    delta = latest.median - previous.median
    arrow = "▲" if delta > 0 else "▼"
    title = f"{latest.category.name} price moved"
    title = title[: Notification._meta.get_field("title").max_length]
    body = (
        f"₱{previous.median:.2f} → ₱{latest.median:.2f} / {latest.unit} "
        f"({arrow} ₱{abs(delta):.2f})"
    )
    body = body[: Notification._meta.get_field("body").max_length]

    farmers = (
        Listing.objects.filter(
            category_id=category_id,
            unit=unit,
            status=Listing.Status.ACTIVE,
            is_free=False,
            price__isnull=False,
            farmer__is_active=True,
        )
        .values_list("farmer_id", flat=True)
        .distinct()
    )

    created = []
    for farmer_id in farmers:
        with transaction.atomic():
            # get_or_create plus the partial unique constraint closes the
            # check-then-create race between two command runs.
            notification, was_created = Notification.objects.get_or_create(
                recipient_id=farmer_id,
                kind=Notification.Kind.PRICE_CHANGE,
                url=url,
                defaults={"title": title, "body": body},
            )
            if not was_created:
                continue
            queue_email(
                notification,
                f"price:{farmer_id}:{category_id}:{unit}:{day}",
            )
        created.append(notification)
    return created


def notify_saved_search_matches(listing_id):
    """Tell each visitor whose saved search a newly live listing matches.

    One notice per search per listing: a farmer editing a live listing, or
    restoring a sold-out one, does not repeat a match that was already sent.
    The listing's own farmer is skipped even if they saved the same search.
    """

    from listings.models import Listing, SavedSearch

    try:
        listing = Listing.objects.select_related("category", "farmer").get(
            pk=listing_id
        )
    except Listing.DoesNotExist:
        return []
    if (
        listing.status != Listing.Status.ACTIVE
        or not listing.farmer.is_active
    ):
        return []

    price = "Free" if listing.is_free else f"₱{listing.price:.2f} / {listing.unit}"
    created = []
    searches = (
        SavedSearch.objects.filter(user__is_active=True)
        .exclude(user_id=listing.farmer_id)
        .select_related("user", "category")
    )
    for saved in searches:
        if not saved.matches(listing):
            continue
        title = f"“{saved.label}” has a new match"
        title = title[: Notification._meta.get_field("title").max_length]
        body = f"{listing.title} · {listing.category.name} · {price}"
        body = body[: Notification._meta.get_field("body").max_length]
        with transaction.atomic():
            notification, was_created = Notification.objects.get_or_create(
                recipient_id=saved.user_id,
                kind=Notification.Kind.SAVED_SEARCH,
                saved_search=saved,
                listing=listing,
                defaults={
                    "title": title,
                    "body": body,
                    "url": reverse(
                        "listing_detail", args=[listing.public_id]
                    ),
                },
            )
            if not was_created:
                continue
            queue_email(
                notification,
                f"saved-search:{saved.pk}:{listing.pk}",
            )
        created.append(notification)
    return created


def notify_report_filed(report_id):
    """Escalate a fraud, pricing or abuse report to every active staff member.

    A report is a complaint, not a verdict, so this only puts it in front of
    the people who can act on it — in the bell list, never an email, because
    staff already hold the queue. A general report stays in the queue without
    an alert; the SRS escalates only the three named kinds.
    """

    from django.contrib.auth import get_user_model

    from staffpanel.models import Report

    try:
        report = Report.objects.select_related("listing").get(pk=report_id)
    except Report.DoesNotExist:
        return []

    if report.reason == Report.Reason.OTHER:
        return []

    title = f"Report: {report.get_reason_display()}"
    title = title[: Notification._meta.get_field("title").max_length]
    body = report.subject_label
    if report.message:
        body = f"{body} — {preview(report.message)}"
    body = body[: Notification._meta.get_field("body").max_length]
    url = reverse("staff_report_detail", args=[report.pk])

    recipients = get_user_model().objects.filter(
        is_staff=True, is_active=True
    )
    return [
        Notification.objects.create(
            recipient=recipient,
            actor=report.reporter,
            kind=Notification.Kind.REPORT,
            listing=report.listing,
            title=title,
            body=body,
            url=url,
        )
        for recipient in recipients
    ]


def queue_email(notification, dedupe_key):
    """Queue one email unless the recipient opted out or one is already queued."""

    recipient = notification.recipient
    profile = getattr(recipient, "profile", None)
    if not recipient.email or (profile is not None and not profile.email_notifications):
        return None
    if email_is_recent(dedupe_key):
        return None
    try:
        return NotificationDelivery.objects.create(
            notification=notification,
            channel=NotificationDelivery.Channel.EMAIL,
            dedupe_key=dedupe_key,
        )
    except IntegrityError:
        # Another worker queued the same logical email first.
        return None


def send_email(delivery):
    """Send one queued email. The caller records success or failure."""

    notification = delivery.notification
    recipient = notification.recipient
    templates = {
        Notification.Kind.OFFER: OFFER_EMAIL_TEMPLATE,
        Notification.Kind.LISTING_EXPIRY: EXPIRY_EMAIL_TEMPLATE,
        Notification.Kind.PRICE_CHANGE: PRICE_CHANGE_EMAIL_TEMPLATE,
        Notification.Kind.SAVED_SEARCH: SAVED_SEARCH_EMAIL_TEMPLATE,
        Notification.Kind.REVIEW_RECEIVED: EVENT_EMAIL_TEMPLATE,
        Notification.Kind.LISTING_RESTOCKED: EVENT_EMAIL_TEMPLATE,
    }
    template = templates.get(notification.kind, EMAIL_TEMPLATE)
    context = {
        "notification": notification,
        "recipient": recipient,
        "url": absolute_url(notification.url),
        "profile_url": absolute_url(reverse("profile")),
    }
    profile = getattr(recipient, "profile", None)
    language = getattr(profile, "language", "") or settings.LANGUAGE_CODE
    # The visitor chose the language on the site; the same catalog renders
    # the queued email so the notice matches the pages they read.
    with translation.override(language):
        send_mail(
            subject=notification.title,
            message=render_to_string(template, context),
            html_message=render_to_string(
                template.replace(".txt", ".html"), context
            ),
            from_email=None,
            recipient_list=[recipient.email],
            fail_silently=False,
        )


def mark_sent(delivery):
    delivery.status = NotificationDelivery.Status.SENT
    delivery.sent_at = timezone.now()
    delivery.next_attempt_at = None
    delivery.last_error = ""
    delivery.save(
        update_fields=[
            "status",
            "sent_at",
            "next_attempt_at",
            "last_error",
            "updated_at",
        ]
    )


def mark_failed(delivery, error):
    """Record a failed attempt and schedule the next one, or give up."""

    delivery.attempts += 1
    delivery.last_error = str(error)[:2000]
    if delivery.attempts >= MAX_DELIVERY_ATTEMPTS:
        delivery.status = NotificationDelivery.Status.FAILED
        delivery.next_attempt_at = None
    else:
        delivery.status = NotificationDelivery.Status.PENDING
        # Two minutes, then four. The cap matters little at this volume but
        # keeps a permanently broken address from retrying forever.
        delay = timedelta(minutes=min(2**delivery.attempts, 30))
        delivery.next_attempt_at = timezone.now() + delay
    delivery.save(
        update_fields=[
            "status",
            "attempts",
            "next_attempt_at",
            "last_error",
            "updated_at",
        ]
    )

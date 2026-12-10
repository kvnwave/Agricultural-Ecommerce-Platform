"""Staff-only visibility into listings, prices and transactions."""

import statistics
from datetime import timedelta
from decimal import Decimal

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db.models import Count, Q, Sum
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.dateparse import parse_date
from django.views.decorators.http import require_POST

from accounts import lockout
from accounts.models import Profile, User
from accounts.usernames import generate_username
from chat.models import ContactEvent
from config.permissions import (
    CREATE_STAFF,
    MANAGE_MARKET_DATA,
    MODERATE_LISTINGS,
    capability_required,
    has_capability,
)
from listings.models import Listing
from notifications.services import notify_report_filed
from orders.models import Order
from pricing.services import category_medians, comparisons

from .audit import record_staff_action
from .forms import ReportForm, StaffAccountForm
from auditlog.models import AuditEntry

from .models import FarmerReport, PriceFlag, Report
from .panel import panel

# Each feed is a sample: the panel is for spotting something odd today, and the
# admin remains the place to edit a row.
FEED_SIZE = 20
# A price this many times above or below its category's median is worth a look.
OUTLIER_RATIO = 3
# Fewer rows than this make a median meaningless; the category is skipped.
MIN_SAMPLE = 5


def price_outliers(medians):
    """Listings far from their category's median, furthest first."""

    listings = (
        Listing.objects.filter(
            status__in=(
                Listing.Status.ACTIVE,
                Listing.Status.SOLD_OUT,
            ),
            is_free=False,
            price__isnull=False,
        )
        .select_related("category", "farmer__profile")
    )

    outliers = []
    for listing in listings:
        centre = medians.get(listing.category.name)
        if not centre:
            continue
        ratio = listing.price / centre
        if ratio >= OUTLIER_RATIO or ratio <= Decimal(1) / OUTLIER_RATIO:
            outliers.append(
                {"listing": listing, "median": centre, "ratio": ratio}
            )

    outliers.sort(key=lambda row: -abs(row["ratio"] - 1))
    return outliers[:FEED_SIZE]


@capability_required(MODERATE_LISTINGS)
def monitor(request):
    """Recent listings, asking prices and deals, with the price outliers."""

    since = timezone.now() - timedelta(days=7)
    regardless = Order.objects.all()

    medians = category_medians()
    roles = {
        row["role"]: row["count"]
        for row in Profile.objects.values("role").annotate(count=Count("id"))
    }

    return panel(
        request,
        "staffpanel/monitor.html",
        {
            "panel_title": "Monitor the marketplace",
            "panel_sub": (
                "Recent listings, asking prices and deals. Editing a row "
                "still happens in the admin."
            ),
            "farmer_count": roles.get(Profile.Role.FARMER, 0),
            "buyer_count": roles.get(Profile.Role.BUYER, 0),
            "active_count": Listing.objects.filter(
                status=Listing.Status.ACTIVE
            ).count(),
            "sold_out_count": Listing.objects.filter(
                status=Listing.Status.SOLD_OUT
            ).count(),
            "order_count": regardless.count(),
            "week_order_count": regardless.filter(created_at__gte=since).count(),
            "gross": regardless.aggregate(total=Sum("total"))["total"] or 0,
            "recent_listings": (
                Listing.objects.select_related("category", "farmer__profile")
                .order_by("-created_at", "-id")[:FEED_SIZE]
            ),
            "recent_orders": (
                Order.objects.select_related("buyer__profile", "farmer__profile")
                .order_by("-created_at", "-id")[:FEED_SIZE]
            ),
            "outliers": price_outliers(medians),
            "medians": sorted(medians.items()),
            "median_ratio": OUTLIER_RATIO,
            "min_sample": MIN_SAMPLE,
            "flagged_ids": set(
                PriceFlag.objects.filter(
                    status=PriceFlag.Status.OPEN,
                    listing__isnull=False,
                ).values_list("listing_id", flat=True)
            ),
            "open_flag_count": PriceFlag.objects.filter(
                status=PriceFlag.Status.OPEN
            ).count(),
            "open_report_count": Report.objects.filter(
                status=Report.Status.OPEN
            ).count(),
        },
    )


@capability_required(MODERATE_LISTINGS)
@require_POST
def flag_price(request, public_id):
    """Put one listing in the pricing queue, with the evidence snapshotted."""

    listing = get_object_or_404(
        Listing.objects.select_related("category", "farmer"),
        public_id=public_id,
    )

    if listing.price is None:
        messages.error(request, "A free listing has no price to review.")
        return redirect("staff_monitor")

    existing = PriceFlag.objects.filter(
        listing=listing,
        status=PriceFlag.Status.OPEN,
    ).first()
    if existing:
        messages.info(request, "“%s” is already flagged." % listing.title)
        return redirect("staff_monitor")

    centre = category_medians().get(listing.category.name)
    ratio = None
    if centre:
        ratio = (listing.price / centre).quantize(Decimal("0.01"))

    PriceFlag.objects.create(
        listing=listing,
        listing_title=listing.title,
        farmer=listing.farmer,
        category_name=listing.category.name,
        price=listing.price,
        unit=listing.unit,
        median_price=centre,
        ratio=ratio,
        flagged_by=request.user,
    )
    record_staff_action(
        request.user,
        AuditEntry.Action.PRICE_FLAGGED,
        listing.title,
        f"{listing.category.name}: ₱{listing.price} / {listing.unit}",
    )
    messages.success(
        request,
        "“%s” is in the pricing queue." % listing.title,
    )
    return redirect("staff_monitor")


def _audit_filters(request):
    """Validated action, actor and date-range filters for the audit page."""

    action = (request.GET.get("action") or "").strip()
    if action not in AuditEntry.Action.values:
        action = ""
    actor = (request.GET.get("actor") or "").strip()
    # Python 3.11+ refuses int() on strings longer than ~4300 digits; a huge
    # filter would otherwise turn the audit page into a 500. User IDs fit 19
    # digits, so anything longer is not an ID.
    if not actor.isdigit() or len(actor) > 19:
        actor = ""

    start = parse_date((request.GET.get("from") or "").strip())
    end = parse_date((request.GET.get("to") or "").strip())
    if start and end and start > end:
        start, end = end, start
    return action, actor, start, end


@capability_required(MODERATE_LISTINGS)
def audit_log(request):
    """The staff action log, newest first, filterable to a slice."""

    action, actor, start, end = _audit_filters(request)
    entries = AuditEntry.objects.select_related("actor__profile")
    if action:
        entries = entries.filter(action=action)
    if actor:
        entries = entries.filter(actor_id=int(actor))
    if start:
        entries = entries.filter(created_at__date__gte=start)
    if end:
        entries = entries.filter(created_at__date__lte=end)

    page_obj = Paginator(entries, 50).get_page(request.GET.get("page"))
    return panel(
        request,
        "staffpanel/audit.html",
        {
            "panel_title": "Staff audit log",
            "panel_sub": (
                "Who did what, kept forever. Only staff actions are "
                "recorded here."
            ),
            "page_obj": page_obj,
            "entries": page_obj.object_list,
            "actions": AuditEntry.Action.choices,
            "actors": (
                User.objects.filter(audit_entries__isnull=False)
                .distinct()
                .order_by("email")
            ),
            "selected_action": action,
            "selected_actor": actor,
            "from_date": start.isoformat() if start else "",
            "to_date": end.isoformat() if end else "",
        },
    )


@capability_required(MANAGE_MARKET_DATA)
def flags(request):
    """The pricing queue: everything open, then what was settled recently."""

    return panel(
        request,
        "staffpanel/flags.html",
        {
            "panel_title": "Pricing queue",
            "panel_sub": (
                "Flags raised from the monitor. Clearing one says the price "
                "is fine; actioning one says it was dealt with on the "
                "listing."
            ),
            "open_flags": (
                PriceFlag.objects.filter(status=PriceFlag.Status.OPEN)
                .select_related("listing", "farmer__profile", "flagged_by")
                .order_by("created_at", "id")
            ),
            "settled_flags": (
                PriceFlag.objects.exclude(status=PriceFlag.Status.OPEN)
                .select_related("listing", "farmer__profile", "resolved_by")
                .order_by("-resolved_at", "-id")[:20]
            ),
        },
    )


def _queue_return(request, fallback):
    """Where a queue action goes back to.

    The dashboard sends ``next=dashboard``. Only that word is accepted, because
    a path or a URL in the form body would otherwise become a redirect target
    an attacker could choose.
    """

    if request.POST.get("next") == "dashboard":
        return redirect("admin:index")
    return redirect(fallback)


@capability_required(MODERATE_LISTINGS)
@require_POST
def flag_resolve(request, flag_id):
    """Close one flag as cleared or actioned, with an optional note."""

    flag = get_object_or_404(PriceFlag, pk=flag_id)
    outcome = request.POST.get("outcome")
    if outcome not in {
        PriceFlag.Status.CLEARED,
        PriceFlag.Status.ACTIONED,
    }:
        messages.error(request, "Choose Cleared or Actioned.")
        return _queue_return(request, "staff_flags")

    if not flag.is_open:
        messages.info(request, "That flag was already settled.")
        return _queue_return(request, "staff_flags")

    flag.status = outcome
    flag.note = (request.POST.get("note") or "").strip()[:1000]
    flag.resolved_by = request.user
    flag.resolved_at = timezone.now()
    flag.save(
        update_fields=["status", "note", "resolved_by", "resolved_at"]
    )
    record_staff_action(
        request.user,
        AuditEntry.Action.PRICE_FLAG_CLEARED
        if outcome == PriceFlag.Status.CLEARED
        else AuditEntry.Action.PRICE_FLAG_ACTIONED,
        flag.listing_title,
        flag.note,
    )
    messages.success(
        request,
        "“%s” is marked %s."
        % (flag.listing_title, flag.get_status_display().lower()),
    )
    return _queue_return(request, "staff_flags")


@login_required
def report_create(request):
    """File a report against a listing or an account.

    The subject comes from the page the reporter clicked, never from a form
    field: a report cannot be re-pointed at a different listing by editing the
    POST body.
    """

    listing = None
    reported_user = None
    order = None

    # A dispute about a deal is opened from that deal, so the report carries
    # the transaction, its listing and the counterparty without a field the
    # reporter could point somewhere else.
    order_id = request.GET.get("order")
    if order_id:
        order = get_object_or_404(
            Order.objects.select_related("listing", "buyer", "farmer"),
            public_id=order_id,
        )
        if request.user.pk not in (order.buyer_id, order.farmer_id):
            # The deal belongs to its two parties; a stranger gets the same 404
            # a missing id would, so deal ids cannot be probed.
            raise Http404("Deal not found.")
        listing = order.listing
        reported_user = (
            order.farmer if request.user.pk == order.buyer_id else order.buyer
        )
    else:
        listing_id = request.GET.get("listing")
        if listing_id:
            listing = get_object_or_404(Listing, public_id=listing_id)
            if listing.farmer_id == request.user.pk:
                messages.error(request, "You cannot report your own listing.")
                return redirect("listing_detail", public_id=listing.public_id)

        username = request.GET.get("user")
        if username and listing is None:
            reported_user = get_object_or_404(User, username__iexact=username)
            if reported_user.pk == request.user.pk:
                messages.error(request, "You cannot report your own account.")
                return redirect("profile")

    if order:
        kind = Report.Kind.ORDER
        subject = f"{order.listing_title} — ₱{order.total:.2f}"
        kind_label = "deal"
    elif listing:
        kind, subject = Report.Kind.LISTING, listing.title
        kind_label = "listing"
    elif reported_user:
        kind, subject = Report.Kind.USER, reported_user.profile.public_name
        kind_label = "account"
    else:
        kind, subject = Report.Kind.OTHER, "General report"
        # No target to name: the form reads "Report a problem" and its lead
        # drops the doubled subject.
        kind_label = ""

    if request.method == "POST":
        form = ReportForm(request.POST)
        if form.is_valid():
            report = form.save(commit=False)
            report.kind = kind
            report.subject_label = subject[:140]
            report.reporter = request.user
            report.listing = listing
            report.reported_user = reported_user
            report.order = order
            report.save()
            # A named reason is the SRS's escalation trigger; a general report
            # waits in the queue without ringing every staff bell.
            if report.reason != Report.Reason.OTHER:
                notify_report_filed(report.pk)
            messages.success(
                request,
                "Thanks — staff will review your report.",
            )
            return redirect("listings")
    else:
        form = ReportForm()

    return render(
        request,
        "staffpanel/report_form.html",
        {
            "form": form,
            "kind": kind,
            "kind_label": kind_label,
            "subject": subject,
            "listing": listing,
            "reported_user": reported_user,
            "order": order,
        },
    )


@capability_required(MODERATE_LISTINGS)
def report_detail(request, report_id):
    """One complaint, with the record staff are meant to read it against.

    The SRS limits the system's role in a dispute to providing the logged
    contact and the listing details, so this page shows the deal snapshot, the
    contact event, the offers and the newest messages. It changes nothing:
    settling still happens through `report_resolve`.
    """

    report = get_object_or_404(
        Report.objects.select_related(
            "reporter__profile",
            "reported_user__profile",
            "listing",
            "order__buyer__profile",
            "order__farmer__profile",
            "resolved_by",
        ),
        pk=report_id,
    )

    order = report.order
    conversation = order.conversation if order else None
    contacts = (
        ContactEvent.objects.filter(conversation=conversation)
        .select_related("buyer__profile", "farmer__profile")
        if conversation
        else ContactEvent.objects.none()
    )

    message_total = 0
    messages = []
    offers = []
    if conversation:
        message_total = conversation.messages.count()
        # The newest 50, shown oldest-first: enough to read the exchange, not
        # the whole history of a thread that may span months.
        messages = list(
            conversation.messages.select_related("sender__profile").order_by(
                "-id"
            )[:50]
        )
        messages.reverse()
        offers = list(
            conversation.offers.select_related(
                "buyer__profile", "decided_by"
            ).order_by("created_at", "id")
        )

    return panel(
        request,
        "staffpanel/report_detail.html",
        {
            "panel_title": report.subject_label,
            "panel_sub": "One complaint, with the evidence behind it.",
            "report": report,
            "order": order,
            "conversation": conversation,
            "contacts": contacts,
            "offers": offers,
            # Not ``messages``: that name belongs to Django's flash messages,
            # which base.html renders. Shadowing it hid every redirect notice.
            "thread_messages": messages,
            "message_total": message_total,
        },
    )


@capability_required(MODERATE_LISTINGS)
def reports(request):
    """The complaint queue: everything open, then what was settled recently."""

    return panel(
        request,
        "staffpanel/reports.html",
        {
            "panel_title": "Reports and disputes",
            "panel_sub": (
                "Complaints filed by buyers and farmers. Resolving one "
                "records what staff did; dismissing one records why no "
                "action was needed."
            ),
            "open_reports": (
                Report.objects.filter(status=Report.Status.OPEN)
                .select_related("reporter__profile", "listing", "reported_user__profile")
                .order_by("created_at", "id")
            ),
            "settled_reports": (
                Report.objects.exclude(status=Report.Status.OPEN)
                .select_related("reporter__profile", "resolved_by")
                .order_by("-resolved_at", "-id")[:20]
            ),
        },
    )


@capability_required(MODERATE_LISTINGS)
@require_POST
def report_resolve(request, report_id):
    """Close one report as resolved or dismissed, with a note."""

    report = get_object_or_404(Report, pk=report_id)
    outcome = request.POST.get("outcome")
    if outcome not in {Report.Status.RESOLVED, Report.Status.DISMISSED}:
        messages.error(request, "Choose Resolved or Dismissed.")
        return _queue_return(request, "staff_reports")

    if not report.is_open:
        messages.info(request, "That report was already settled.")
        return _queue_return(request, "staff_reports")

    report.status = outcome
    report.resolution = (request.POST.get("note") or "").strip()[:2000]
    report.resolved_by = request.user
    report.resolved_at = timezone.now()
    report.save(
        update_fields=["status", "resolution", "resolved_by", "resolved_at"]
    )
    record_staff_action(
        request.user,
        AuditEntry.Action.REPORT_RESOLVED
        if outcome == Report.Status.RESOLVED
        else AuditEntry.Action.REPORT_DISMISSED,
        report.subject_label,
        report.resolution,
    )
    messages.success(
        request,
        "“%s” is marked %s."
        % (report.subject_label, report.get_status_display().lower()),
    )
    return _queue_return(request, "staff_reports")


@capability_required(MODERATE_LISTINGS)
@require_POST
def report_suspend(request, report_id):
    """Suspend the account a report names, keeping it attached to the report.

    Suspension is the SRS's "possible" outcome, so staff choose it; nothing
    here fires automatically. Reinstating is the ordinary accounts action.
    """

    report = get_object_or_404(
        Report.objects.select_related("reported_user", "listing__farmer"),
        pk=report_id,
    )
    back = redirect("staff_report_detail", report_id=report.pk)
    if not report.is_open:
        messages.info(request, "That report was already settled.")
        return back
    if report.suspended_user_id:
        messages.info(
            request, "An account was already suspended from this report."
        )
        return back

    account = report.reported_user or (
        report.listing.farmer if report.listing else None
    )
    if account is None:
        messages.error(request, "This report names no account to suspend.")
        return back
    if account.pk == request.user.pk:
        messages.error(request, "You cannot suspend your own account.")
        return back
    if account.is_superuser:
        messages.error(request, "Superusers cannot be suspended here.")
        return back

    account.is_active = False
    account.save(update_fields=["is_active"])
    report.suspended_user = account
    report.suspended_at = timezone.now()
    report.save(update_fields=["suspended_user", "suspended_at"])
    record_staff_action(
        request.user,
        AuditEntry.Action.ACCOUNT_SUSPENDED,
        account.profile.public_name,
        f"From report: {report.subject_label}",
    )
    messages.success(
        request,
        "%s is suspended pending investigation."
        % account.profile.public_name,
    )
    return back


@capability_required(MODERATE_LISTINGS)
def users(request):
    """Find an account by name or email, and act on its role or status."""

    role = request.GET.get("role") or ""
    state = request.GET.get("status") or ""
    query = (request.GET.get("q") or "").strip()[:100]

    accounts = User.objects.select_related("profile").order_by(
        "-date_joined", "-id"
    )
    if role in Profile.Role.values:
        accounts = accounts.filter(profile__role=role)
    if state == "suspended":
        accounts = accounts.filter(is_active=False)
    elif state == "active":
        accounts = accounts.filter(is_active=True)
    if query:
        accounts = accounts.filter(
            Q(email__icontains=query)
            | Q(username__icontains=query)
            | Q(profile__display_name__icontains=query)
        )

    page_obj = Paginator(accounts, 25).get_page(request.GET.get("page"))
    return panel(
        request,
        "staffpanel/users.html",
        {
            "panel_title": "Accounts",
            "panel_sub": (
                "Search, roles, suspension and price access. A suspended "
                "account cannot sign in, and its listings leave the "
                "marketplace without being deleted."
            ),
            "page_obj": page_obj,
            "accounts": page_obj.object_list,
            "roles": Profile.Role.choices,
            "selected_role": role,
            "selected_status": state,
            "query": query,
            "suspended_count": User.objects.filter(is_active=False).count(),
            # The creation form is drawn only for the account allowed to use
            # it; the POST is refused for everyone else regardless.
            "can_create_staff": has_capability(request.user, CREATE_STAFF),
            # Same gate as handing out the officer role: a super-administrator.
            "can_suspend_pricing": bool(request.user.is_superuser),
        },
    )


@capability_required(CREATE_STAFF)
@require_POST
def user_create(request):
    """Create a staff account that has no usable password yet.

    Only a super-administrator holds the capability, so a staff account cannot
    add more staff or hand out the officer role. Nothing here chooses a
    credential: the owner sets a password through the ordinary reset link.
    """

    form = StaffAccountForm(request.POST)
    if not form.is_valid():
        for errors in form.errors.values():
            for error in errors:
                messages.error(request, error)
        return redirect("staff_users")

    email = form.cleaned_data["email"]
    account = User.objects.create_user(
        username=generate_username(),
        email=email,
        password=None,
    )
    account.is_staff = True
    account.save(update_fields=["is_staff"])
    account.profile.set_role(form.cleaned_data["role"])
    record_staff_action(
        request.user,
        AuditEntry.Action.STAFF_CREATED,
        email,
        f"Role: {account.profile.get_role_display()}",
    )
    messages.success(
        request,
        "%s now has a staff account with no password. Send them a password "
        "reset link so they can set one." % email,
    )
    return redirect("staff_users")


@capability_required(MODERATE_LISTINGS)
@require_POST
def user_unlock(request, user_id):
    """Clear a sign-in lockout for the account with this id."""

    account = get_object_or_404(User, pk=user_id)
    lockout.clear(account)
    # allauth keeps its own per-email failed sign-in counter, so clearing the
    # profile alone leaves the right password refused until that expires.
    lockout.clear_provider_throttle(account, request)
    record_staff_action(
        request.user,
        AuditEntry.Action.ACCOUNT_UNLOCKED,
        account.profile.public_name,
    )
    messages.success(
        request,
        "%s can sign in again." % account.profile.public_name,
    )
    return redirect("staff_users")


@capability_required(MODERATE_LISTINGS)
@require_POST
def user_status(request, user_id):
    """Suspend or reinstate one account.

    A suspended account cannot sign in, and browse already leaves out listings
    whose farmer is inactive, so suspension takes their produce off the
    marketplace without deleting any of it.
    """

    account = get_object_or_404(User, pk=user_id)
    if account.pk == request.user.pk:
        messages.error(request, "You cannot change your own account status.")
        return redirect("staff_users")
    if account.is_superuser:
        messages.error(request, "Superusers cannot be suspended here.")
        return redirect("staff_users")

    account.is_active = not account.is_active
    account.save(update_fields=["is_active"])
    # A suspension usually needs why; the audit entry carries the note so the
    # next staff member reading the queue does not have to ask.
    note = (request.POST.get("note") or "").strip()[:200]
    record_staff_action(
        request.user,
        AuditEntry.Action.ACCOUNT_RESTORED
        if account.is_active
        else AuditEntry.Action.ACCOUNT_SUSPENDED,
        account.profile.public_name,
        f"Reason: {note}" if note and not account.is_active else "",
    )
    messages.success(
        request,
        "%s is now %s."
        % (
            account.profile.public_name,
            "active" if account.is_active else "suspended",
        ),
    )
    return redirect("staff_users")


@capability_required(MODERATE_LISTINGS)
@require_POST
def user_role(request, user_id):
    """Switch one account between buyer and farmer."""

    account = get_object_or_404(User.objects.select_related("profile"), pk=user_id)
    if account.pk == request.user.pk:
        messages.error(request, "You cannot change your own role.")
        return redirect("staff_users")

    role = request.POST.get("role")
    if role not in Profile.Role.values:
        messages.error(request, "Choose buyer or farmer.")
        return redirect("staff_users")

    # A privileged role is only granted or removed by a super-administrator.
    # The panel is staff-only, so without this a plain staff account could
    # promote itself or anyone else to market data officer.
    if (
        role == Profile.Role.MARKET_OFFICER
        or account.profile.role == Profile.Role.MARKET_OFFICER
    ) and not request.user.is_superuser:
        messages.error(
            request,
            "Only a super-administrator can grant or remove the market data officer role.",
        )
        return redirect("staff_users")

    profile = account.profile
    previous_role = profile.role
    profile.set_role(role)
    if role == Profile.Role.MARKET_OFFICER:
        action = AuditEntry.Action.OFFICER_GRANTED
    elif previous_role == Profile.Role.MARKET_OFFICER:
        action = AuditEntry.Action.OFFICER_REVOKED
    else:
        action = AuditEntry.Action.ROLE_CHANGED
    record_staff_action(
        request.user,
        action,
        profile.public_name,
        f"{previous_role} -> {role}",
    )
    messages.success(
        request,
        "%s is now a %s." % (profile.public_name, profile.get_role_display().lower()),
    )
    return redirect("staff_users")


@capability_required(CREATE_STAFF)
@require_POST
def user_pricing(request, user_id):
    """Suspend or restore one account's market-price access.

    The SRS lets an administrator suspected of manipulated or unverified
    pricing lose the entry privilege pending investigation, without closing the
    account or stripping its role. Only a super-administrator toggles it, the
    same gate as granting the officer role; the account keeps every other
    power, so the panel stays usable for whoever is investigating.
    """

    account = get_object_or_404(
        User.objects.select_related("profile"), pk=user_id
    )
    if account.pk == request.user.pk:
        messages.error(request, "You cannot change your own price access.")
        return redirect("staff_users")

    profile = account.profile
    fields = [
        "pricing_suspended_at",
        "pricing_suspended_by",
        "pricing_suspension_note",
    ]
    if profile.pricing_suspended_at:
        profile.pricing_suspended_at = None
        profile.pricing_suspended_by = None
        profile.pricing_suspension_note = ""
        profile.save(update_fields=fields)
        record_staff_action(
            request.user,
            AuditEntry.Action.PRICE_ACCESS_RESTORED,
            profile.public_name,
        )
        messages.success(
            request,
            "%s can use the market price pages again." % profile.public_name,
        )
    else:
        profile.pricing_suspended_at = timezone.now()
        profile.pricing_suspended_by = request.user
        profile.pricing_suspension_note = (
            request.POST.get("note") or ""
        ).strip()[:200]
        profile.save(update_fields=fields)
        record_staff_action(
            request.user,
            AuditEntry.Action.PRICE_ACCESS_SUSPENDED,
            profile.public_name,
            profile.pricing_suspension_note,
        )
        messages.success(
            request,
            "%s is suspended from market price access pending investigation."
            % profile.public_name,
        )
    return redirect("staff_users")


def _report_range(request):
    """An inclusive date range for a staff report, defaulting to 30 days."""

    end = parse_date((request.GET.get("to") or "").strip())
    start = parse_date((request.GET.get("from") or "").strip())
    if end is None:
        end = timezone.localdate()
    if start is None:
        start = end - timedelta(days=29)
    if start > end:
        start, end = end, start
    # One request never walks more than a year of history.
    if (end - start).days > 365:
        start = end - timedelta(days=365)
    return start, end


@capability_required(MODERATE_LISTINGS)
def admin_commodity_report(request):
    """Commodity price entries per staff member over a date range.

    A "commodity entry" is a PriceFlag: it names the commodity, the asking
    price and unit, and the staff member who raised or settled it. Counting
    those rows answers who entered what, per admin, without a second table.
    """

    start, end = _report_range(request)
    actor = (request.GET.get("actor") or "").strip()
    if not actor.isdigit() or len(actor) > 19:
        actor = ""

    raised = PriceFlag.objects.filter(
        created_at__date__range=(start, end)
    ).select_related("flagged_by__profile", "listing")
    settled = PriceFlag.objects.filter(
        resolved_at__date__range=(start, end)
    ).select_related("resolved_by__profile", "listing")
    if actor:
        raised = raised.filter(flagged_by_id=int(actor))
        settled = settled.filter(resolved_by_id=int(actor))

    summary = {}

    def add(user, kind, flag):
        if user is None:
            return
        row = summary.setdefault(
            user.pk,
            {
                "admin": user,
                "raised": 0,
                "settled": 0,
                "commodities": {},
            },
        )
        row[kind] += 1
        name = flag.category_name
        row["commodities"][name] = row["commodities"].get(name, 0) + 1

    for flag in raised:
        add(flag.flagged_by, "raised", flag)
    for flag in settled:
        add(flag.resolved_by, "settled", flag)

    rows = []
    for flag in raised:
        rows.append(
            {
                "when": flag.created_at,
                "admin": flag.flagged_by,
                "action": "Raised",
                "commodity": flag.category_name,
                "price": flag.price,
                "unit": flag.unit,
                "listing": flag.listing,
                "listing_title": flag.listing_title,
                "outcome": flag.get_status_display(),
            }
        )
    for flag in settled:
        rows.append(
            {
                "when": flag.resolved_at,
                "admin": flag.resolved_by,
                "action": "Settled",
                "commodity": flag.category_name,
                "price": flag.price,
                "unit": flag.unit,
                "listing": flag.listing,
                "listing_title": flag.listing_title,
                "outcome": flag.get_status_display(),
            }
        )
    rows.sort(key=lambda row: row["when"], reverse=True)

    page_obj = Paginator(rows, 50).get_page(request.GET.get("page"))
    return panel(
        request,
        "staffpanel/admin_report.html",
        {
            "panel_title": "Commodity entries per admin",
            "panel_sub": (
                "Price entries raised and settled by each staff member, over "
                "an inclusive date range."
            ),
            "page_obj": page_obj,
            "rows": page_obj.object_list,
            "summary": sorted(
                summary.values(), key=lambda row: row["admin"].email
            ),
            "admins": (
                User.objects.filter(is_staff=True)
                .select_related("profile")
                .order_by("email")
            ),
            "selected_actor": actor,
            "from_date": start.isoformat(),
            "to_date": end.isoformat(),
            "entry_count": len(rows),
        },
    )


@capability_required(MANAGE_MARKET_DATA)
def prices(request):
    """The marketplace's price beside the published one, per commodity.

    Read-only: the marketplace figure comes from the daily snapshot, the
    external figure from the imported file, and this page only compares them.
    A commodity with nothing published is listed too, so a gap is visible.
    """

    compared = comparisons()
    covered = [row for row in compared if row["external"] is not None]

    return panel(
        request,
        "staffpanel/prices.html",
        {
            "panel_title": "Market prices",
            "panel_sub": (
                "The marketplace's own price beside the price the department "
                "published, per commodity. Read-only."
            ),
            "comparisons": compared,
            "covered_count": len(covered),
            "missing_count": len(compared) - len(covered),
        },
    )


@capability_required(MANAGE_MARKET_DATA)
def analytics(request):
    """One page of totals for users, products, prices and transactions."""

    raw_days = request.GET.get("days", "30")
    days = int(raw_days) if raw_days.isdigit() else 30
    if not 1 <= days <= 365:
        days = 30
    since = timezone.now() - timedelta(days=days)

    deals = Order.objects.all()
    window_deals = list(
        deals.filter(created_at__gte=since)
        .select_related("farmer__profile")
        .annotate(
            reviews_count=Count("offer__reviews__reviewer", distinct=True)
        )
    )
    deal_states = {
        Order.Status.COMPLETED: 0,
        Order.Status.SEMI_COMPLETED: 0,
        Order.Status.AGREED: 0,
    }
    for order in window_deals:
        deal_states[order.status] += 1

    by_farmer = {}
    for order in window_deals:
        row = by_farmer.setdefault(
            order.farmer.profile.public_name,
            {"deals": 0, "gross": Decimal("0.00")},
        )
        row["deals"] += 1
        row["gross"] += order.total
    top_farmers = sorted(
        by_farmer.items(), key=lambda item: -item[1]["gross"]
    )[:5]

    listed_prices = list(
        Listing.objects.filter(
            status=Listing.Status.ACTIVE,
            is_free=False,
            price__isnull=False,
        ).values_list("price", flat=True)
    )

    roles = {
        row["role"]: row["count"]
        for row in Profile.objects.values("role").annotate(count=Count("id"))
    }
    # Labelled for the template: "sold_out" must read "Sold out".
    listing_states = [
        (Listing.Status(row["status"]).label, row["count"])
        for row in Listing.objects.values("status").annotate(count=Count("id"))
    ]

    return panel(
        request,
        "staffpanel/analytics.html",
        {
            "panel_title": "System reports",
            "panel_sub": (
                "Totals for users, products, prices and transactions over "
                f"the last {days} days."
            ),
            "days": days,
            "window_options": (7, 30, 90),
            "user_total": sum(roles.values()),
            "new_users": User.objects.filter(date_joined__gte=since).count(),
            "suspended_users": User.objects.filter(is_active=False).count(),
            "roles": sorted(roles.items()),
            "listing_states": sorted(listing_states),
            "listing_total": sum(count for _, count in listing_states),
            "new_listings": Listing.objects.filter(created_at__gte=since).count(),
            "by_category": (
                Listing.objects.filter(
                    status__in=(
                        Listing.Status.ACTIVE,
                        Listing.Status.SOLD_OUT,
                    )
                )
                .values("category__name")
                .annotate(count=Count("id"))
                .order_by("-count", "category__name")[:10]
            ),
            "median_price": statistics.median(listed_prices) if listed_prices else None,
            "deal_total": deals.count(),
            "window_deal_count": len(window_deals),
            "window_gross": sum(
                (order.total for order in window_deals), Decimal("0.00")
            ),
            "all_gross": deals.aggregate(total=Sum("total"))["total"] or 0,
            "deal_states": [
                (Order.Status(state).label, count)
                for state, count in deal_states.items()
            ],
            "top_farmers": top_farmers,
            "open_flags": PriceFlag.objects.filter(
                status=PriceFlag.Status.OPEN
            ).count(),
            "open_reports": Report.objects.filter(
                status=Report.Status.OPEN
            ).count(),
        },
    )


@capability_required(MODERATE_LISTINGS)
def user_report(request, user_id):
    """Generate, or list, one farmer's activity snapshot.

    Every figure is written when Generate is pressed and never recomputed, so
    a later price edit, a new deal or a settled complaint cannot restate an
    earlier report. The range is swapped if backwards, like the history page.
    """

    from django.core.exceptions import PermissionDenied

    from orders.models import Order
    from reviews.models import Review

    account = get_object_or_404(User, pk=user_id)
    if account.profile.role != Profile.Role.FARMER:
        raise PermissionDenied("Only a farmer has a report.")

    today = timezone.localdate()
    default_from = today - timedelta(days=29)

    if request.method == "POST":
        date_from = parse_date(request.POST.get("from") or "") or default_from
        date_to = parse_date(request.POST.get("to") or "") or today
        if date_from > date_to:
            date_from, date_to = date_to, date_from
        window = (date_from, date_to)

        listings = Listing.objects.filter(
            farmer=account, created_at__date__range=window
        )
        orders = list(
            Order.objects.filter(
                farmer=account, created_at__date__range=window
            )
        )
        statuses = [order.status for order in orders]
        report = FarmerReport.objects.create(
            farmer=account,
            date_from=date_from,
            date_to=date_to,
            generated_by=request.user,
            generated_by_label=request.user.profile.public_name,
            listings_count=listings.count(),
            active_listings=listings.filter(
                status=Listing.Status.ACTIVE
            ).count(),
            deals_count=len(orders),
            gross=sum((order.total for order in orders), Decimal("0")),
            agreed_deals=statuses.count(Order.Status.AGREED),
            completed_deals=statuses.count(Order.Status.COMPLETED),
            semi_completed_deals=statuses.count(
                Order.Status.SEMI_COMPLETED
            ),
            reviews_count=Review.objects.filter(
                reviewee=account, created_at__date__range=window
            ).count(),
            open_flags=PriceFlag.objects.filter(
                farmer=account, status=PriceFlag.Status.OPEN
            ).count(),
            open_reports=Report.objects.filter(
                status=Report.Status.OPEN,
            ).filter(
                Q(reported_user=account)
                | Q(listing__farmer=account)
                | Q(order__farmer=account)
            ).distinct().count(),
        )
        record_staff_action(
            request.user,
            AuditEntry.Action.FARMER_REPORT_GENERATED,
            report.farmer.profile.public_name,
        )
        messages.success(
            request, "Generated a report for %s." % report.farmer.profile.public_name
        )
        return redirect("staff_user_report", user_id=account.pk)

    return panel(
        request,
        "staffpanel/farmer_report.html",
        {
            "panel_title": "Farmer report",
            "panel_sub": (
                "A snapshot of one farmer's listings, deals and reviews "
                "over a date range."
            ),
            "account": account,
            "reports": FarmerReport.objects.filter(farmer=account),
            "default_from": default_from,
            "default_to": today,
        },
    )

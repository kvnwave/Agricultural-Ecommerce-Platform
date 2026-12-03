import hashlib
import secrets
from datetime import datetime, timedelta
from urllib.parse import urlencode

from allauth.account.models import EmailAddress
from allauth.account.views import EmailView, PasswordChangeView, PasswordSetView
from allauth.mfa.utils import is_mfa_enabled
from allauth.socialaccount.models import SocialAccount
from allauth.socialaccount.providers import registry
from allauth.socialaccount.views import ConnectionsView
from django.conf import settings
from django.contrib import messages
from django.contrib.auth import get_user_model, logout
from django.contrib.auth.decorators import login_required
from django.core.cache import cache
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import Paginator
from django.core.validators import validate_email
from django.db import IntegrityError, transaction
from django.db.models import Avg, Count
from django.utils import timezone
from django.http import (
    Http404,
    HttpResponse,
    HttpResponsePermanentRedirect,
    HttpResponseRedirect,
)
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import NoReverseMatch, reverse, reverse_lazy
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from config.throttling import allow as allow_request
from listings.models import Listing
from listings.views import LISTINGS_PER_PAGE, with_is_liked, with_likes_total
from orders.views import purchases_context, sales_context
from reviews.models import Review

from . import usernames
from .deletion import anonymize_account
from .emails import send_account_email
from .forms import (
    DeactivateAccountForm,
    ProfileForm,
    SOCIAL_SIGNUP_ROLE_SESSION_KEY,
    UsernameChangeForm,
)
from .models import Follow, Profile

# Profile tabs are server-rendered and selected with `?tab=`. The settings,
# sales and orders tabs exist only on the owner page; the public page has
# listings and about. Sales is a farmer's own deals; Orders is a buyer's
# purchase history, kept for a farmer who has bought something.
PROFILE_TABS = ("listings", "about", "reviews", "sales", "orders", "settings")
PUBLIC_PROFILE_TABS = ("listings", "about", "reviews")
PUBLIC_LISTING_STATUSES = (Listing.Status.ACTIVE, Listing.Status.SOLD_OUT)
# Reviews are prose, so fewer fit comfortably than a grid of cards.
REVIEWS_PER_PAGE = 10

# Django message levels mapped onto the four levels `X-Flash-Level` accepts.
_FLASH_LEVELS = {
    "debug": "info",
    "info": "info",
    "success": "success",
    "warning": "warning",
    "error": "error",
}


def _is_htmx(request):
    return request.headers.get("HX-Request") == "true"


def _flash_headers(request):
    """Drain stored messages into headers for an htmx swap.

    An htmx response swaps only a fragment, so the flash stack in `base.html`
    is not re-rendered; `static/js/flash.js` reads these headers instead. The
    messages must be consumed here or they would appear on the next full page.
    """

    headers = {}
    for message in messages.get_messages(request):
        headers["X-Flash-Message"] = str(message)
        headers["X-Flash-Level"] = _FLASH_LEVELS.get(message.level_tag, "info")
    return headers


def _redirect_to_reauthentication(response):
    """Follow an allauth reauthentication trip from inside an htmx dialog."""

    if isinstance(response, (HttpResponseRedirect, HttpResponsePermanentRedirect)):
        location = response.get("Location", "")
        if "reauthenticate" in location:
            return HttpResponse(status=204, headers={"HX-Redirect": location})
    return response


def _security_context(request):
    """The Settings tab facts, shared by the page and its card fragment."""

    cooldown_ends = None
    if not request.user.is_staff:
        cooldown_ends = usernames.username_cooldown_ends(request.user)
    return {
        "cooldown_ends": cooldown_ends,
        "mfa_enabled": is_mfa_enabled(request.user),
        "google_connected": SocialAccount.objects.filter(
            user=request.user, provider="google"
        ).exists(),
    }


def _profile_listings(user, viewer, *, public_only):
    """The listings a profile shows, paginated by the caller.

    Owners get every status in their dashboard order; visitors get only what
    is publicly browsable, with the save state annotated for the card.
    """

    listings = (
        user.listings.select_related("category")
        .prefetch_related("images")
        .order_by("-created_at", "-id")
    )
    if public_only:
        listings = listings.filter(status__in=PUBLIC_LISTING_STATUSES)
        return with_is_liked(with_likes_total(listings), viewer)
    return with_likes_total(listings)


def _profile_location(user):
    """A location for the About section.

    The barangay taken from the first published listing wins; older rows carry
    `Profile.location`, and a farmer who has neither falls back to the most
    recent public listing location, which is already shown on browse cards.
    """

    barangay = (user.profile.barangay or "").strip()
    if barangay:
        return barangay
    location = (user.profile.location or "").strip()
    if location:
        return location
    return (
        user.listings.filter(status__in=PUBLIC_LISTING_STATUSES)
        .exclude(meetup_location="")
        .order_by("-created_at", "-id")
        .values_list("meetup_location", flat=True)
        .first()
        or ""
    )


def _review_summary(user):
    """Rating average and count per role, in one grouped query."""

    rows = (
        Review.objects.filter(reviewee=user)
        .values("role")
        .annotate(average=Avg("rating"), total=Count("id"))
    )
    return {row["role"]: row for row in rows}


def _review_context(user, params):
    """The review sections a profile shows, and the one being listed.

    The section for the person's current role is always present; the other
    appears only when reviews already exist in it, so a buyer who was rated
    and later started selling keeps both headings.
    """

    summary = _review_summary(user)
    # An officer never trades, so neither heading fits: "as a seller" is false
    # for an account that cannot list, and "as a buyer" for one that cannot
    # buy. An empty state that names either would contradict the role.
    if user.profile.role == Profile.Role.MARKET_OFFICER:
        primary = None
        other = None
        roles = []
    else:
        primary = (
            Review.Role.SELLER
            if user.profile.role == Profile.Role.FARMER
            else Review.Role.BUYER
        )
        other = (
            Review.Role.BUYER
            if primary == Review.Role.SELLER
            else Review.Role.SELLER
        )
        roles = [primary]
        if summary.get(other, {}).get("total"):
            roles.append(other)

    labels = {
        Review.Role.SELLER: "As a seller",
        Review.Role.BUYER: "As a buyer",
    }
    sections = [
        {
            "role": role,
            "label": labels[role],
            "average": (summary.get(role) or {}).get("average"),
            "total": (summary.get(role) or {}).get("total", 0),
        }
        for role in roles
    ]

    requested = (params.get("rrole") or "").strip()
    active = requested if requested in roles else primary
    active_page = Paginator(
        Review.objects.filter(reviewee=user, role=active).select_related(
            "reviewer__profile"
        ),
        REVIEWS_PER_PAGE,
    ).get_page(params.get("rpage"))

    seller_row = summary.get(Review.Role.SELLER) or {}
    buyer_row = summary.get(Review.Role.BUYER) or {}
    primary_row = (summary.get(primary) or {}) if primary else {}
    if primary == Review.Role.SELLER:
        rating_role_label = "seller"
    elif primary == Review.Role.BUYER:
        rating_role_label = "buyer"
    else:
        rating_role_label = None
    return {
        "seller_rating": seller_row.get("average"),
        "seller_review_count": seller_row.get("total", 0),
        "buyer_rating": buyer_row.get("average"),
        "buyer_review_count": buyer_row.get("total", 0),
        # The header and About row show the role this profile represents.
        "profile_rating": primary_row.get("average"),
        "profile_review_count": primary_row.get("total", 0),
        # Which heading an empty state belongs to, and whether the other role
        # has something to show, so "no reviews" never contradicts it.
        "rating_role_label": rating_role_label,
        "other_role_review_count": (
            (summary.get(other) or {}).get("total", 0) if other else 0
        ),
        "review_sections": sections,
        "review_role": active,
        "review_page_obj": active_page,
        "reviews": active_page.object_list,
    }


@login_required
def profile_view(request):
    profile = request.user.profile
    # Read the purchase history before choosing the tab: a farmer who bought
    # something before switching roles keeps it reachable, instead of losing
    # the Orders tab (and the history behind it) on the role change.
    purchases = purchases_context(request.user, request.GET.get("page"))
    is_farmer = profile.role == Profile.Role.FARMER
    # A submitted form always belongs to the settings tab, even when the POST
    # target lost its query string, so validation errors are never hidden.
    if request.method == "POST":
        tab = "settings"
    else:
        tab = request.GET.get("tab", "listings")
        if tab not in PROFILE_TABS:
            tab = "listings"
        if (
            tab == "orders"
            and profile.role == Profile.Role.FARMER
            and not purchases["has_purchase_history"]
        ):
            tab = "listings"
        # Sales belongs to a seller: a buyer asking for it lands on their
        # listings, exactly as a farmer asking for Orders without a purchase
        # does above.
        if tab == "sales" and not is_farmer:
            tab = "listings"

    if request.method == "POST":
        limit, window = settings.PROFILE_UPLOAD_RATE
        if not allow_request(
            "profile-upload",
            request.user.pk,
            limit=limit,
            window=window,
        ):
            return HttpResponse(
                "Too many profile updates. Try again later.",
                status=429,
            )
        form = ProfileForm(request.POST, request.FILES, instance=profile)
        if form.is_valid():
            form.save()
            messages.success(request, "Your profile was updated.")
            return redirect("profile")
    else:
        form = ProfileForm(instance=profile)

    page_obj = Paginator(
        _profile_listings(request.user, request.user, public_only=False),
        LISTINGS_PER_PAGE,
    ).get_page(request.GET.get("page"))

    context = {
        "form": form,
        # The dialog opens with the profile form's no-JS link (`&edit=1`),
        # and stays open after a failed save so its errors are visible.
        "edit_open": request.method == "POST" or bool(request.GET.get("edit")),
        "tab": tab,
        "profile_user": request.user,
        "is_owner": True,
        "page_obj": page_obj,
        "listings": page_obj.object_list,
        "listing_count": page_obj.paginator.count,
        "about_location": _profile_location(request.user),
    }
    context.update(_security_context(request))
    context.update(_review_context(request.user, request.GET))
    context.update(purchases)
    if is_farmer:
        # The farmer's own deals, on the profile they land on rather than a
        # page away. The sales page renders the same context.
        context.update(sales_context(request.user, request.GET.get("page")))
    context["follower_count"] = Follow.objects.filter(
        farmer=request.user
    ).count()
    return render(request, "accounts/accounts.html", context)


@login_required
@require_POST
def profile_deactivate(request):
    """Close the owner's own account, after proving it is the owner.

    A logged-in session is not enough: a borrowed browser would let anyone
    close somebody's account, so the owner re-enters the password, or types
    the username when the account has no usable password. Closing also
    replaces the password hash, which invalidates the session on every other
    device instead of leaving it alive until it expires.
    """

    form = DeactivateAccountForm(request.POST, user=request.user)
    if not form.is_valid():
        for errors in form.errors.values():
            for error in errors:
                messages.error(request, error)
        return redirect(f"{reverse('profile')}?tab=settings")

    user = request.user
    profile = user.profile
    profile.deactivated_at = timezone.now()
    profile.deactivated_by = user
    profile.save(update_fields=["deactivated_at", "deactivated_by"])

    user.is_active = False
    user.set_unusable_password()
    user.save(update_fields=["is_active", "password"])
    logout(request)
    messages.info(
        request,
        "Your account is closed. Its listings have left the marketplace and "
        "its deal history is kept, as the privacy notice describes.",
    )
    return redirect("home")


@login_required
@require_POST
def profile_delete(request):
    """Delete the account by anonymizing it; the deal record stays.

    The same proof as closing, for the same reason: a signed-in session is not
    ownership. Deletion is not reversible, which is why it is a separate
    button that says so.
    """

    form = DeactivateAccountForm(request.POST, user=request.user)
    if not form.is_valid():
        for errors in form.errors.values():
            for error in errors:
                messages.error(request, error)
        return redirect(f"{reverse('profile')}?tab=settings")

    anonymize_account(request.user)
    logout(request)
    messages.info(
        request,
        "Your account was deleted. Your deals stay readable under "
        "\u201cDeleted account\u201d, as the privacy notice describes.",
    )
    return redirect("home")


@login_required
@require_GET
def security_card(request):
    """The Security card alone, refetched after a dialog changes something."""

    context = _security_context(request)
    context["tab"] = "settings"
    return render(request, "accounts/_profile_settings.html", context)


@require_GET
def public_profile(request, username):
    """Read-only seller shopfront. Buyers and anonymous visitors get the same
    view: public listings, join date, location, and no settings or email."""

    profile_user = get_object_or_404(
        get_user_model().objects.select_related("profile"),
        username__iexact=username,
        is_active=True,
    )
    if profile_user.profile.role != Profile.Role.FARMER:
        raise Http404("No seller with that username.")

    tab = request.GET.get("tab", "listings")
    if tab not in PUBLIC_PROFILE_TABS:
        tab = "listings"

    page_obj = Paginator(
        _profile_listings(profile_user, request.user, public_only=True),
        LISTINGS_PER_PAGE,
    ).get_page(request.GET.get("page"))

    context = {
        "profile_user": profile_user,
        "is_owner": False,
        "tab": tab,
        "page_obj": page_obj,
        "listings": page_obj.object_list,
        "listing_count": page_obj.paginator.count,
        "about_location": _profile_location(profile_user),
        "follower_count": Follow.objects.filter(farmer=profile_user).count(),
        # A farmer previewing their own shopfront sees the count, never a
        # button that would 403 against themselves.
        "can_follow": (
            request.user.is_authenticated
            and request.user.pk != profile_user.pk
        ),
        "is_following": (
            request.user.is_authenticated
            and Follow.objects.filter(
                follower=request.user, farmer=profile_user
            ).exists()
        ),
    }
    context.update(_review_context(profile_user, request.GET))
    return render(request, "accounts/public_profile.html", context)


@login_required
@require_POST
def follow_toggle(request, username):
    """Follow or unfollow a seller. Only the visitor's own feed changes."""

    farmer = get_object_or_404(
        get_user_model().objects.select_related("profile"),
        username__iexact=username,
        is_active=True,
    )
    if farmer.profile.role != Profile.Role.FARMER:
        raise Http404("No seller with that username.")
    if farmer.pk == request.user.pk:
        raise PermissionDenied("You cannot follow yourself.")

    limit, window = settings.FOLLOW_RATE
    if not allow_request("follow", request.user.pk, limit=limit, window=window):
        response = HttpResponse(
            "Too many follow changes. Try again later.", status=429
        )
        response["Retry-After"] = str(window)
        return response

    # The button submits the state it wants, not "flip", so a double click or a
    # retried request lands on the same result. A page rendered before the
    # field existed keeps the old toggle behavior.
    desired = request.POST.get("follow")
    follow = Follow.objects.filter(follower=request.user, farmer=farmer).first()
    name = farmer.profile.public_name
    if desired == "1" or (desired is None and follow is None):
        Follow.objects.get_or_create(follower=request.user, farmer=farmer)
        if follow is None:
            messages.success(request, f"You now follow {name}.")
    elif follow is not None:
        follow.delete()
        messages.info(request, f"You stopped following {name}.")

    # Stay on the tab the button was clicked from. The form sends a tab name,
    # never a URL: the value is checked against this page's tabs, so the
    # redirect target is always built here from `reverse`.
    tab = request.POST.get("tab", "")
    target = reverse("farmer_profile", args=[farmer.username])
    if tab in PUBLIC_PROFILE_TABS:
        target = f"{target}?{urlencode({'tab': tab})}"
    return redirect(target)


@login_required
@require_POST
def become_farmer(request):
    """Let a buyer opt into selling without creating a second account."""

    profile = request.user.profile
    if profile.role == Profile.Role.MARKET_OFFICER:
        messages.error(
            request,
            "A market data officer account cannot sell. Use a buyer or farmer account.",
        )
        return redirect("profile")
    if profile.role != Profile.Role.FARMER:
        profile.set_role(Profile.Role.FARMER)
        messages.success(
            request,
            "Your account can now create listings. Add produce to get started.",
        )
    return redirect("profile")


class SecurityEmailView(EmailView):
    """allauth's email management, rendered as the Settings dialog body.

    Only the template and the response shape change: the addresses list, the
    add/remove/primary/re-send actions, and allauth's rate limits are the same
    code. A plain (non-htmx) request goes to the full allauth page.
    """

    template_name = "accounts/_security_email.html"
    success_url = reverse_lazy("security_email")

    def dispatch(self, request, *args, **kwargs):
        if not _is_htmx(request):
            return redirect("account_email")
        return super().dispatch(request, *args, **kwargs)

    def get_form(self, form_class=None):
        form = super().get_form(form_class)
        form.fields["email"].widget.attrs.update(
            {
                "class": (
                    "w-full rounded-xl border border-mist bg-paper px-3.5 py-2.5 "
                    "text-sm text-ink placeholder:text-mute focus:border-leaf "
                    "focus:outline-none focus:ring-2 focus:ring-leaf/40"
                ),
                "autocomplete": "email",
                "placeholder": "you@example.com",
            }
        )
        return form

    def form_valid(self, form):
        return self._htmx_result(super().form_valid(form))

    def post(self, request, *args, **kwargs):
        return self._htmx_result(super().post(request, *args, **kwargs))

    def _htmx_result(self, response):
        """Re-render the dialog instead of redirecting back to itself."""

        # A reauthentication trip must leave the dialog, not be swapped into
        # it, so resolve that before deciding how to answer.
        response = _redirect_to_reauthentication(response)
        if not isinstance(
            response, (HttpResponseRedirect, HttpResponsePermanentRedirect)
        ):
            return response
        headers = _flash_headers(self.request)
        headers["HX-Trigger"] = "security-changed"
        # The address list is fresh; the add field should be blank again.
        self.__dict__.pop("_cached_form", None)
        response = render(
            self.request, self.template_name, self.get_context_data()
        )
        for name, value in headers.items():
            response[name] = value
        return response


class _SecurityPasswordMixin:
    template_name = "accounts/_security_password.html"

    def get_form(self, form_class=None):
        form = super().get_form(form_class)
        for field in form.fields.values():
            field.widget.attrs.setdefault(
                "class",
                (
                    "w-full rounded-xl border border-mist bg-paper px-3.5 py-2.5 "
                    "text-sm text-ink focus:border-leaf focus:outline-none "
                    "focus:ring-2 focus:ring-leaf/40"
                ),
            )
        return form

    def form_valid(self, form):
        super().form_valid(form)
        headers = _flash_headers(self.request)
        headers.setdefault("X-Flash-Message", "Your password was updated.")
        headers.setdefault("X-Flash-Level", "success")
        headers["HX-Trigger"] = "security-done"
        return HttpResponse(status=204, headers=headers)


class SecurityPasswordChangeView(_SecurityPasswordMixin, PasswordChangeView):
    pass


class SecurityPasswordSetView(_SecurityPasswordMixin, PasswordSetView):
    pass


class SecurityConnectionsView(ConnectionsView):
    """allauth's connected accounts, as the Google dialog body.

    `DisconnectForm` still does the removal, and its `account` field is what the
    row's Remove button posts.
    """

    template_name = "accounts/_security_google.html"
    success_url = reverse_lazy("security_google")

    def dispatch(self, request, *args, **kwargs):
        if not _is_htmx(request):
            return redirect("socialaccount_connections")
        return super().dispatch(request, *args, **kwargs)

    def form_valid(self, form):
        super().form_valid(form)
        headers = _flash_headers(self.request)
        headers.setdefault("X-Flash-Message", "The account was disconnected.")
        headers.setdefault("X-Flash-Level", "success")
        headers["HX-Trigger"] = "security-done"
        return HttpResponse(status=204, headers=headers)


@login_required
def security_email(request):
    return SecurityEmailView.as_view()(request)


@login_required
@require_http_methods(["GET", "POST"])
def security_google(request):
    return SecurityConnectionsView.as_view()(request)


# ---------------------------------------------------------------------------
# Changing the sign-in email.
#
# Email is the login identifier, so replacing it proves both ends: a 6-digit
# code typed in the dialog for the address on file, then a link sent to the new
# address. Nothing is written until the link is opened, and the swap happens in
# one transaction that re-checks the address is still free.
# ---------------------------------------------------------------------------

EMAIL_CHANGE_OTP_TTL = 600
EMAIL_CHANGE_OTP_ATTEMPTS = 5
EMAIL_CHANGE_LINK_TTL = 3600
EMAIL_CHANGE_VERIFIED_KEY = "email_change_verified_at"
EMAIL_CHANGE_RESEND_SECONDS = 60


def _email_change_otp_key(user_id):
    return f"email-change-otp:{user_id}"


def _email_change_link_key(token):
    return f"email-change-link:{token}"


def _hash_code(user_id, code):
    return hashlib.sha256(f"{user_id}:{code}".encode("utf-8")).hexdigest()


def _email_change_resend_key(user_id):
    return f"email-change-sent:{user_id}"


def _email_change_resend_wait(user_id):
    """Seconds left on the resend cooldown, or zero."""

    sent_at = cache.get(_email_change_resend_key(user_id))
    if not sent_at:
        return 0
    elapsed = timezone.now().timestamp() - sent_at
    return max(0, int(EMAIL_CHANGE_RESEND_SECONDS - elapsed))


def _mask_email(email):
    """`j***e@example.com`: recognisable without naming the full address."""

    local, _, domain = (email or "").partition("@")
    if not domain or not local:
        return email or ""
    if len(local) <= 2:
        masked = local[:1] + "*"
    else:
        masked = local[0] + "*" * (len(local) - 2) + local[-1]
    return f"{masked}@{domain}"


def _send_email_code(user, code):
    send_account_email(
        "Your sign-in code",
        user.email,
        "accounts/email/email_change_code.txt",
        "accounts/email/email_change_code.html",
        {"code": code},
    )


def _email_change_verified(request):
    """True for ten minutes after a correct code for this session."""

    raw = request.session.get(EMAIL_CHANGE_VERIFIED_KEY)
    if not raw:
        return False
    try:
        verified_at = datetime.fromisoformat(raw)
    except ValueError:
        return False
    if timezone.is_naive(verified_at):
        verified_at = timezone.make_aware(verified_at)
    return timezone.now() - verified_at < timedelta(seconds=EMAIL_CHANGE_OTP_TTL)


def _new_email_error(user, new_email):
    """Why ``new_email`` cannot become the sign-in address, or None."""

    if not new_email:
        return "Enter the new email address."
    try:
        validate_email(new_email)
    except ValidationError:
        return "Enter a valid email address."
    if new_email == user.email.lower():
        return "That is already your email address."
    taken = (
        get_user_model().objects.filter(email__iexact=new_email)
        .exclude(pk=user.pk)
        .exists()
        or EmailAddress.objects.filter(email__iexact=new_email)
        .exclude(user=user)
        .exists()
    )
    if taken:
        return "That email address is already in use."
    return None


@login_required
@require_http_methods(["GET", "POST"])
def security_email_change(request):
    """The steps of the email change, rendered into the Email dialog."""

    if not _is_htmx(request):
        return redirect("profile")

    user = request.user
    step = (request.POST.get("step") or request.GET.get("step") or "").strip()
    context = {
        "step": "idle",
        "current_email": user.email,
        "error": None,
    }

    if step == "idle":
        # Cancel and a fresh open end the verified window as well.
        request.session.pop(EMAIL_CHANGE_VERIFIED_KEY, None)
    if step == "warn":
        context["step"] = "warn"
    elif request.method == "POST" and step == "send-code":
        wait = _email_change_resend_wait(user.pk)
        if wait:
            context["step"] = "code"
            context["notice"] = (
                f"We emailed a 6-digit code to {_mask_email(user.email)}."
            )
            context["error"] = f"Wait {wait} seconds before asking for a new code."
            context["resend_available_in"] = wait
        elif not allow_request("email-change", user.pk, limit=5, window=600):
            context["step"] = "warn"
            context["error"] = "Too many requests. Try again in a few minutes."
        else:
            code = f"{secrets.randbelow(10**6):06d}"
            cache.set(
                _email_change_otp_key(user.pk),
                {"code": _hash_code(user.pk, code), "attempts": 0},
                EMAIL_CHANGE_OTP_TTL,
            )
            _send_email_code(user, code)
            cache.set(
                _email_change_resend_key(user.pk),
                timezone.now().timestamp(),
                EMAIL_CHANGE_RESEND_SECONDS,
            )
            context["step"] = "code"
            context["notice"] = (
                f"We emailed a 6-digit code to {_mask_email(user.email)}."
            )
            context["resend_available_in"] = EMAIL_CHANGE_RESEND_SECONDS
    elif request.method == "POST" and step == "verify-code":
        stored = cache.get(_email_change_otp_key(user.pk))
        code = (request.POST.get("code") or "").strip()
        if not stored:
            context["step"] = "warn"
            context["error"] = "That code expired. Ask for a new one."
        elif stored["attempts"] >= EMAIL_CHANGE_OTP_ATTEMPTS:
            cache.delete(_email_change_otp_key(user.pk))
            context["step"] = "warn"
            context["error"] = "Too many tries. Ask for a new code."
        elif not secrets.compare_digest(stored["code"], _hash_code(user.pk, code)):
            stored["attempts"] += 1
            cache.set(_email_change_otp_key(user.pk), stored, EMAIL_CHANGE_OTP_TTL)
            context["step"] = "code"
            context["error"] = "That code is not right. Try again."
            context["notice"] = (
                f"We emailed a 6-digit code to {_mask_email(user.email)}."
            )
            context["resend_available_in"] = _email_change_resend_wait(user.pk)
        else:
            cache.delete(_email_change_otp_key(user.pk))
            request.session[EMAIL_CHANGE_VERIFIED_KEY] = timezone.now().isoformat()
            context["step"] = "new"
    elif request.method == "POST" and step == "request-new":
        if not _email_change_verified(request):
            context["step"] = "warn"
            context["error"] = (
                "Confirm the code we sent to your current address first."
            )
        else:
            new_email = (request.POST.get("email") or "").strip().lower()
            error = _new_email_error(user, new_email)
            if error:
                context["step"] = "new"
                context["error"] = error
                context["new_email"] = new_email
            else:
                token = secrets.token_urlsafe(32)
                cache.set(
                    _email_change_link_key(token),
                    {"user_id": user.pk, "new_email": new_email},
                    EMAIL_CHANGE_LINK_TTL,
                )
                link = request.build_absolute_uri(
                    reverse("security_email_confirm", args=[token])
                )
                send_account_email(
                    "Confirm your new sign-in email",
                    new_email,
                    "accounts/email/email_change_confirm.txt",
                    "accounts/email/email_change_confirm.html",
                    {"link": link},
                )
                # The link carries the proof for the new address; the session
                # marker must not be reused for a second change.
                request.session.pop(EMAIL_CHANGE_VERIFIED_KEY, None)
                context["step"] = "sent"
                context["new_email"] = new_email
                context["new_email_display"] = _mask_email(new_email)
    elif _email_change_verified(request):
        # A confirmed code stays open for ten minutes: returning to the step
        # (or reopening the dialog) resumes at the new-address form.
        context["step"] = "new"

    return render(request, "accounts/_email_change.html", context)


@require_GET
def security_email_confirm(request, token):
    """Apply a pending email change. The link is the proof of the new inbox."""

    pending = cache.get(_email_change_link_key(token))
    redirect_to_settings = redirect(f"{reverse('profile')}?tab=settings")
    if not pending:
        messages.error(
            request, "That confirmation link has expired. Start the change again."
        )
        return redirect_to_settings
    # Single use: a replayed link finds nothing.
    cache.delete(_email_change_link_key(token))

    user = get_object_or_404(
        get_user_model(), pk=pending["user_id"], is_active=True
    )
    new_email = pending["new_email"]
    old_email = user.email

    try:
        with transaction.atomic():
            locked_user = get_user_model().objects.select_for_update().get(pk=user.pk)
            # The address may have been claimed between the request and the
            # click; refuse instead of breaking either account.
            if (
                get_user_model()
                .objects.filter(email__iexact=new_email)
                .exclude(pk=locked_user.pk)
                .exists()
            ):
                raise IntegrityError("email taken")
            address = (
                EmailAddress.objects.select_for_update()
                .filter(user=locked_user)
                .order_by("pk")
                .first()
            )
            if (
                EmailAddress.objects.filter(email__iexact=new_email)
                .exclude(user=locked_user)
                .exists()
            ):
                raise IntegrityError("email taken")

            old_email = locked_user.email
            locked_user.email = new_email
            locked_user.save(update_fields=["email"])
            # One address per account: the existing row is replaced, never a
            # second one added. If the row is missing, create the verified one.
            if address is None:
                EmailAddress.objects.create(
                    user=locked_user, email=new_email, verified=True, primary=True
                )
            else:
                address.email = new_email
                address.verified = True
                address.primary = True
                address.save(update_fields=["email", "verified", "primary"])
    except IntegrityError:
        messages.error(
            request,
            "That email address is already in use. Nothing was changed.",
        )
        return redirect_to_settings

    if old_email and old_email.lower() != new_email:
        send_account_email(
            "Your sign-in email was changed",
            old_email,
            "accounts/email/email_change_done.txt",
            "accounts/email/email_change_done.html",
            {"new_email": new_email},
        )

    messages.success(request, f"Your sign-in email is now {new_email}.")
    return redirect_to_settings


@login_required
@require_http_methods(["GET", "POST"])
def security_password(request):
    """The password dialog: change when set, set when the account has none."""

    if not _is_htmx(request):
        return redirect("account_change_password")
    view_class = (
        SecurityPasswordChangeView
        if request.user.has_usable_password()
        else SecurityPasswordSetView
    )
    return _redirect_to_reauthentication(view_class.as_view()(request))


@login_required
@require_http_methods(["GET", "POST"])
def username_change(request):
    htmx = _is_htmx(request)
    cooldown_ends = None
    if not request.user.is_staff:
        cooldown_ends = usernames.username_cooldown_ends(request.user)

    if request.method == "POST" and cooldown_ends is None:
        form = UsernameChangeForm(request.POST, user=request.user)
        if form.is_valid():
            try:
                usernames.change_username(
                    request.user,
                    form.cleaned_data["username"],
                    actor=request.user,
                )
            except usernames.UsernameCooldownError as exc:
                cooldown_ends = exc.available_at
                form.add_error(
                    None,
                    "You can change your username again on "
                    f"{exc.available_at:%b %d, %Y}.",
                )
            except usernames.UsernameTakenError:
                form.add_error("username", "That username is already taken.")
            except usernames.UsernameUnchangedError:
                form.add_error("username", "That is already your username.")
            else:
                messages.success(request, "Your username was updated.")
                if htmx:
                    headers = _flash_headers(request)
                    headers["HX-Trigger"] = "security-done"
                    return HttpResponse(status=204, headers=headers)
                return redirect("profile")
    else:
        form = UsernameChangeForm(user=request.user)

    return render(
        request,
        "accounts/_username_dialog.html"
        if htmx
        else "accounts/username_change.html",
        {"form": form, "cooldown_ends": cooldown_ends},
    )


@require_GET
def social_signup_start(request, provider, role):
    """Remember the chosen role before allauth sends the user to a provider."""

    # The officer role is never chosen here: signup offers the two marketplace
    # roles, and this URL is reachable by anyone.
    if role not in (Profile.Role.BUYER, Profile.Role.FARMER):
        raise Http404("Unknown account type.")

    provider_ids = {provider_class.id for provider_class in registry.get_class_list()}
    if provider not in provider_ids:
        raise Http404("Unknown social provider.")
    # Installed but without credentials: the redirect would land on a provider
    # login that cannot start, so treat it as unavailable instead.
    if provider not in settings.SOCIALACCOUNT_PROVIDERS:
        raise Http404("Social provider is not configured.")

    try:
        login_url = reverse(f"{provider}_login")
    except NoReverseMatch:
        raise Http404("Social provider login is unavailable.")

    request.session[SOCIAL_SIGNUP_ROLE_SESSION_KEY] = role
    return redirect(login_url)

from allauth.mfa.utils import is_mfa_enabled
from allauth.socialaccount.models import SocialAccount
from allauth.socialaccount.providers import registry
from django.conf import settings
from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import NoReverseMatch, reverse
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from config.throttling import allow as allow_request
from listings.models import Listing
from listings.views import LISTINGS_PER_PAGE, with_is_liked, with_likes_total

from . import usernames
from .forms import ProfileForm, SOCIAL_SIGNUP_ROLE_SESSION_KEY, UsernameChangeForm
from .models import Profile

# Profile tabs are server-rendered and selected with `?tab=`. The settings tab
# exists only on the owner page; the public page has listings and about.
PROFILE_TABS = ("listings", "about", "settings")
PUBLIC_PROFILE_TABS = ("listings", "about")
PUBLIC_LISTING_STATUSES = (Listing.Status.ACTIVE, Listing.Status.SOLD_OUT)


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

    `Profile.location` has no edit form yet, so fall back to the farmer's most
    recent public listing location, which is already shown on browse cards.
    """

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


@login_required
def profile_view(request):
    profile = request.user.profile
    # A submitted form always belongs to the settings tab, even when the POST
    # target lost its query string, so validation errors are never hidden.
    if request.method == "POST":
        tab = "settings"
    else:
        tab = request.GET.get("tab", "listings")
        if tab not in PROFILE_TABS:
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

    cooldown_ends = None
    if not request.user.is_staff:
        cooldown_ends = usernames.username_cooldown_ends(request.user)

    page_obj = Paginator(
        _profile_listings(request.user, request.user, public_only=False),
        LISTINGS_PER_PAGE,
    ).get_page(request.GET.get("page"))

    return render(
        request,
        "accounts/accounts.html",
        {
            "form": form,
            "cooldown_ends": cooldown_ends,
            "mfa_enabled": is_mfa_enabled(request.user),
            "google_connected": SocialAccount.objects.filter(
                user=request.user, provider="google"
            ).exists(),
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
        },
    )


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

    return render(
        request,
        "accounts/public_profile.html",
        {
            "profile_user": profile_user,
            "is_owner": False,
            "tab": tab,
            "page_obj": page_obj,
            "listings": page_obj.object_list,
            "listing_count": page_obj.paginator.count,
            "about_location": _profile_location(profile_user),
        },
    )


@login_required
@require_POST
def become_farmer(request):
    """Let a buyer opt into selling without creating a second account."""

    profile = request.user.profile
    if profile.role != Profile.Role.FARMER:
        profile.role = Profile.Role.FARMER
        profile.save(update_fields=["role"])
        messages.success(
            request,
            "Your account can now create listings. Add produce to get started.",
        )
    return redirect("profile")


@login_required
@require_http_methods(["GET", "POST"])
def username_change(request):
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
                return redirect("profile")
    else:
        form = UsernameChangeForm(user=request.user)

    return render(
        request,
        "accounts/username_change.html",
        {"form": form, "cooldown_ends": cooldown_ends},
    )


@require_GET
def social_signup_start(request, provider, role):
    """Remember the chosen role before allauth sends the user to a provider."""

    if role not in Profile.Role.values:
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

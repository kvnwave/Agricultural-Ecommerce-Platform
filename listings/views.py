from datetime import timedelta
from functools import wraps

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import (
    BooleanField,
    Count,
    Exists,
    IntegerField,
    Max,
    OuterRef,
    Q,
    Subquery,
    Value,
)
from django.db.models.functions import Coalesce
from django.http import Http404, HttpResponseForbidden
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_http_methods, require_POST

from accounts.models import Profile, User
from config.throttling import throttle_response

from .forms import ListingForm
from .models import Category, Listing, ListingLike

PUBLIC_LISTING_STATUSES = (Listing.Status.ACTIVE, Listing.Status.SOLD_OUT)
LISTINGS_PER_PAGE = 24
SEARCH_QUERY_MAX_LENGTH = 100
SEARCH_MAX_TERMS = 8


def with_likes_total(queryset):
    """Annotate ``likes_total`` without joining the likes table.

    ``Count("likes")`` adds a ``LEFT OUTER JOIN`` and ``GROUP BY``, which also
    slows ``Paginator.count``. A correlated subquery keeps the count query on
    the listings table alone.
    """

    return queryset.annotate(
        likes_total=Coalesce(
            Subquery(
                ListingLike.objects.filter(listing=OuterRef("pk"))
                .values("listing")
                .annotate(total=Count("pk"))
                .values("total"),
                output_field=IntegerField(),
            ),
            0,
        )
    )


def with_is_liked(queryset, user):
    """Annotate ``is_liked`` for the signed-in user; false for anonymous."""

    if not user.is_authenticated:
        return queryset.annotate(
            is_liked=Value(False, output_field=BooleanField())
        )
    liked = ListingLike.objects.filter(listing=OuterRef("pk"), user=user)
    return queryset.annotate(is_liked=Exists(liked))


def public_listings(queryset=None):
    """Listings any visitor may see: public status and an active farmer."""

    queryset = Listing.objects.all() if queryset is None else queryset
    return queryset.filter(
        status__in=PUBLIC_LISTING_STATUSES,
        farmer__is_active=True,
    )


def search_filter(queryset, query):
    """Match every term against any searchable field.

    Each term is ANDed so "fresh tomatoes" narrows the result, while each
    term is ORed across fields so a farmer's first and last name can live in
    separate columns. Usernames are internal and deliberately not searched.
    """

    for term in query.split()[:SEARCH_MAX_TERMS]:
        queryset = queryset.filter(
            Q(title__icontains=term)
            | Q(description__icontains=term)
            | Q(category__name__icontains=term)
            | Q(farmer__first_name__icontains=term)
            | Q(farmer__last_name__icontains=term)
            | Q(farmer__profile__display_name__icontains=term)
        )
    return queryset


def listing_limit_message(user):
    """Return why ``user`` cannot create another listing, or ``None``.

    Archived and deleted listings are excluded from the open cap but still
    count toward the rolling daily creation limit.
    """

    open_count = user.listings.exclude(status=Listing.Status.ARCHIVED).count()
    if open_count >= Listing.MAX_OPEN_LISTINGS:
        return (
            f"You can keep at most {Listing.MAX_OPEN_LISTINGS} open listings. "
            "Archive or delete one before creating another."
        )

    created_today = user.listing_creation_events.filter(
        created_at__gte=timezone.now() - timedelta(days=1)
    ).count()
    if created_today >= Listing.MAX_LISTINGS_PER_DAY:
        return (
            f"You can create at most {Listing.MAX_LISTINGS_PER_DAY} listings "
            "in 24 hours. Try again later."
        )
    return None


def farmer_required(view_func):
    """Allow only authenticated accounts that registered as farmers."""

    @login_required
    @wraps(view_func)
    def wrapped(request, *args, **kwargs):
        if request.user.profile.role != Profile.Role.FARMER:
            raise PermissionDenied("Only farmer accounts can sell produce.")
        return view_func(request, *args, **kwargs)

    return wrapped


def listings_view(request):
    """Public marketplace with portable ORM search and basic filters."""

    listings = (
        public_listings()
        .select_related("category", "farmer__profile")
        .prefetch_related("images")
        .order_by("-created_at", "-id")
    )
    listings = with_is_liked(with_likes_total(listings), request.user)

    query = (request.GET.get("q") or "").strip()[:SEARCH_QUERY_MAX_LENGTH]
    if query:
        # Portable across SQLite and Postgres, but icontains cannot use a
        # normal index. Move to full-text or trigram search when the table
        # grows enough for the sequential scan to matter.
        listings = search_filter(listings, query)

    category_slug = (request.GET.get("category") or "").strip()
    if category_slug:
        # An unknown slug means a stale link or a typo. Ignoring it matches
        # the condition filter and keeps the dropdown's "All categories"
        # label truthful instead of showing an empty page.
        if Category.objects.filter(slug=category_slug).exists():
            listings = listings.filter(category__slug=category_slug)
        else:
            category_slug = ""

    condition = (request.GET.get("condition") or "").strip()
    if condition in Listing.Condition.values:
        listings = listings.filter(condition=condition)

    pricing = (request.GET.get("pricing") or "").strip()
    if pricing == "free":
        listings = listings.filter(is_free=True)
    elif pricing == "paid":
        listings = listings.filter(is_free=False)

    page_obj = Paginator(listings, LISTINGS_PER_PAGE).get_page(
        request.GET.get("page")
    )

    return render(
        request,
        "listings/listings.html",
        {
            "page_obj": page_obj,
            "listings": page_obj.object_list,
            "categories": Category.objects.all(),
            "conditions": Listing.Condition.choices,
            "pricing_options": (("free", "Free"), ("paid", "Paid")),
            "query": query,
            "selected_category": category_slug,
            "selected_condition": condition,
            "selected_pricing": pricing,
        },
    )


def listing_detail(request, public_id):
    listing = get_object_or_404(
        with_likes_total(
            Listing.objects.select_related(
                "category", "farmer__profile"
            ).prefetch_related("images")
        ),
        public_id=public_id,
    )

    is_owner = (
        request.user.is_authenticated and listing.farmer_id == request.user.id
    )
    if not is_owner and not (
        listing.status in PUBLIC_LISTING_STATUSES
        and listing.farmer.is_active
    ):
        raise Http404("Listing is not available.")

    is_liked = (
        request.user.is_authenticated
        and ListingLike.objects.filter(
            user=request.user,
            listing=listing,
        ).exists()
    )

    return render(
        request,
        "listings/listing_detail.html",
        {
            "listing": listing,
            "is_owner": is_owner,
            "can_like": listing.status in PUBLIC_LISTING_STATUSES,
            "is_liked": is_liked,
        },
    )


@login_required
@require_POST
def listing_like_toggle(request, public_id):
    """Save or remove a listing for the signed-in user.

    The form sends an explicit ``action`` so a retry or double click cannot
    invert the result. Requests without one keep the old toggle behavior for
    links and older clients.
    """

    throttled = throttle_response(
        request,
        "like",
        "Too many save changes. Try again in a minute.",
    )
    if throttled:
        return throttled

    listing = get_object_or_404(Listing, public_id=public_id)
    like = ListingLike.objects.filter(
        user=request.user,
        listing=listing,
    ).first()

    action = request.POST.get("action")
    if action not in {"like", "unlike"}:
        action = "unlike" if like else "like"

    if action == "like":
        if listing.farmer_id == request.user.id:
            return HttpResponseForbidden("You cannot save your own listing.")
        if not (
            listing.status in PUBLIC_LISTING_STATUSES
            and listing.farmer.is_active
        ):
            raise Http404("Listing is not available.")
        if like is None:
            ListingLike.objects.get_or_create(
                user=request.user,
                listing=listing,
            )
        is_liked = True
    else:
        # A saved listing stays removable after it is archived or drafted;
        # otherwise the like is stuck counting forever.
        if like is not None:
            like.delete()
        is_liked = False

    listing.likes_total = listing.likes.count()

    if request.headers.get("HX-Request") == "true":
        return render(
            request,
            "listings/_like_button.html",
            {
                "listing": listing,
                "is_liked": is_liked,
                "compact": request.POST.get("compact") == "1",
            },
        )

    # Return to the page that submitted the form (the detail page, saved
    # listings, or a card grid). Fall back to the detail page when the form
    # did not include a safe destination.
    candidate = (
        request.POST.get("next")
        or request.GET.get("next")
        or request.META.get("HTTP_REFERER")
    )
    if candidate and url_has_allowed_host_and_scheme(
        candidate,
        allowed_hosts={request.get_host()},
        require_https=request.is_secure(),
    ):
        return redirect(candidate)

    return redirect("listing_detail", public_id=listing.public_id)


@login_required
def liked_listings(request):
    """Listings the signed-in user saved, including sold-out ones."""

    listings = (
        public_listings()
        .filter(likes__user=request.user)
        .select_related("category", "farmer__profile")
        .prefetch_related("images")
        .annotate(
            liked_at=Max(
                "likes__created_at",
                filter=Q(likes__user=request.user),
            )
        )
        .order_by("-liked_at", "-id")
    )
    listings = with_likes_total(listings).annotate(
        # Every listing on this page is saved by the signed-in user.
        is_liked=Value(True, output_field=BooleanField())
    )
    page_obj = Paginator(listings, LISTINGS_PER_PAGE).get_page(
        request.GET.get("page")
    )

    return render(
        request,
        "listings/liked_listings.html",
        {
            "page_obj": page_obj,
            "listings": page_obj.object_list,
        },
    )



@farmer_required
def listing_create(request):
    if request.method == "POST":
        throttled = throttle_response(
            request,
            "listing-write",
            "Too many listing changes. Try again later.",
        )
        if throttled:
            return throttled

        # Scrub uploads before taking the per-farmer lock. Pillow work is
        # slow and would otherwise serialize unrelated requests.
        form = ListingForm(request.POST, request.FILES)
        if form.is_valid():
            with transaction.atomic():
                # Serialize creations per farmer so two concurrent requests
                # cannot both pass the cap check and save.
                User.objects.select_for_update().get(pk=request.user.pk)
                limit_message = listing_limit_message(request.user)
                if limit_message:
                    messages.error(request, limit_message)
                    return redirect("my_listings")

                form.instance.farmer = request.user
                form.save()
            messages.success(request, "Your listing has been created.")
            return redirect("my_listings")
    else:
        limit_message = listing_limit_message(request.user)
        if limit_message:
            messages.error(request, limit_message)
            return redirect("my_listings")
        form = ListingForm()

    return render(
        request,
        "listings/listing_form.html",
        {"form": form, "is_edit": False},
    )


@login_required
def listing_update(request, public_id):
    listing = get_object_or_404(
        Listing,
        public_id=public_id,
        farmer=request.user,
    )

    if request.method == "POST":
        throttled = throttle_response(
            request,
            "listing-write",
            "Too many listing changes. Try again later.",
        )
        if throttled:
            return throttled

        # Validate outside the row lock: scrubbing every upload with Pillow is
        # slow, and holding the lock through it would stall other writers.
        form = ListingForm(request.POST, request.FILES, instance=listing)
        if form.is_valid():
            with transaction.atomic():
                locked = get_object_or_404(
                    Listing.objects.select_for_update(),
                    pk=listing.pk,
                )
                # Recount under the lock so two concurrent edits cannot each
                # remove a different photo and both pass the minimum check.
                error = form.photo_total_error(locked.images.count())
                if error:
                    form.add_error("images", error)
                    listing = locked
                else:
                    for name in form._meta.fields:
                        if name in form.cleaned_data:
                            setattr(locked, name, form.cleaned_data[name])
                    form.instance = locked
                    form.save()

            if not form.errors:
                messages.success(request, "Your listing has been updated.")
                return redirect("my_listings")
        else:
            # ModelForm.construct_instance writes the submitted values onto
            # ``listing`` even when validation fails. Restore the stored row so
            # the page heading and sidebar show the saved title, not the
            # rejected one. The bound form keeps the user's input.
            listing.refresh_from_db()
    else:
        form = ListingForm(instance=listing)

    return render(
        request,
        "listings/listing_form.html",
        {"form": form, "listing": listing, "is_edit": True},
    )


@login_required
@require_http_methods(["GET", "POST"])
def listing_delete(request, public_id):
    listing = get_object_or_404(
        Listing,
        public_id=public_id,
        farmer=request.user,
    )

    if request.method == "POST":
        listing.delete()
        messages.success(request, "Your listing has been deleted.")
        return redirect("my_listings")

    return render(
        request,
        "listings/listing_confirm_delete.html",
        {"listing": listing},
    )


@farmer_required
def my_listings(request):
    listings = (
        request.user.listings.select_related("category")
        .prefetch_related("images")
        .order_by("-created_at", "-id")
    )
    listings = with_likes_total(listings)
    page_obj = Paginator(listings, LISTINGS_PER_PAGE).get_page(
        request.GET.get("page")
    )

    return render(
        request,
        "listings/my_listings.html",
        {
            "page_obj": page_obj,
            "listings": page_obj.object_list,
        },
    )

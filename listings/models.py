import logging
import secrets
import uuid
from decimal import Decimal
from pathlib import Path

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import models, transaction
from django.db.models import Case, F, Value, When
from django.db.models.signals import post_delete, post_save
from django.dispatch import receiver
from django.utils import timezone
from django.utils.text import slugify

from .search import compact, normalize


logger = logging.getLogger(__name__)

CATEGORY_ID_BYTES = 6


def generate_category_id():
    """Return a short URL-safe ID for categories created outside the seed.

    Seeded categories hardcode their IDs in ``listings/category_data.py``;
    categories added through the admin get a random one here so their URL is
    still independent of the slug and the numeric primary key.
    """

    return secrets.token_urlsafe(CATEGORY_ID_BYTES)


def category_icon_upload_path(instance, filename):
    """Store a category photo under its slug with a random name.

    The random name means replacing a photo never writes over the object the
    old row pointed at, which a storage backend may still be serving.
    """

    suffix = Path(filename).suffix.lower() or ".jpg"
    return f"categories/{instance.slug or 'category'}/{uuid.uuid4().hex}{suffix}"


class Category(models.Model):
    """Produce type used to group listings and compare prices.

    Two levels: a parent category such as Vegetables and its subcategories
    such as Tomato. Public category URLs use ``public_id`` and ``slug``, never
    the numeric primary key.
    """

    # Immutable so a shared or bookmarked category URL keeps resolving after
    # the name or slug changes.
    public_id = models.CharField(
        max_length=16,
        unique=True,
        editable=False,
        default=generate_category_id,
    )
    name = models.CharField(max_length=100, unique=True)
    slug = models.SlugField(max_length=100, unique=True, blank=True)
    parent = models.ForeignKey(
        "self",
        on_delete=models.PROTECT,
        related_name="children",
        null=True,
        blank=True,
    )
    # The tile on the category index: a photograph of this kind of produce.
    # Only parents carry one; a subcategory row shows a dot instead. It goes
    # through the configured media backend, so a configured deployment serves
    # it from Supabase Storage and a bare clone from `media/`.
    icon = models.ImageField(upload_to=category_icon_upload_path, blank=True)

    class Meta:
        ordering = ["name"]
        verbose_name_plural = "categories"

    def save(self, *args, **kwargs):
        base = self.slug or slugify(self.name)
        if not base:
            raise ValidationError(
                "Category name must contain at least one letter or number."
            )
        candidate = base
        suffix = 2
        while (
            Category.objects.filter(slug=candidate)
            .exclude(pk=self.pk)
            .exists()
        ):
            candidate = f"{base}-{suffix}"
            suffix += 1
        self.slug = candidate
        super().save(*args, **kwargs)

    def clean(self):
        super().clean()
        if self.parent_id is None:
            return
        if self.parent_id == self.pk:
            raise ValidationError(
                {"parent": "A category cannot be its own parent."}
            )
        # The taxonomy is intentionally two levels; a grandchild would make the
        # category page's parent/child count rules ambiguous.
        if self.parent.parent_id is not None:
            raise ValidationError(
                {"parent": "Subcategories cannot have their own subcategories."}
            )

    def __str__(self):
        return self.name


class PhilippinePlace(models.Model):
    """One PSA PSGC place used to suggest listing locations.

    Regions, provinces, cities/municipalities, and all 42,036 barangays. The
    public OSM geocoders do not carry barangays like Lucena's Market View, so
    the listing form searches this table instead. Loaded by
    ``python manage.py import_psgc`` from the committed
    ``listings/data/psgc_places.csv.gz``.
    """

    class Level(models.TextChoices):
        REGION = "region", "Region"
        PROVINCE = "province", "Province"
        MUNICIPALITY = "municipality", "City or municipality"
        BARANGAY = "barangay", "Barangay"

    # Ranking prefers the broader unit when a query could mean either: typing
    # "lucena" should offer the city before its barangays.
    LEVEL_PRIORITY = {
        Level.REGION: 0,
        Level.PROVINCE: 1,
        Level.MUNICIPALITY: 2,
        Level.BARANGAY: 3,
    }

    # Nine-digit correspondence PSGC codes are the widest in the 3Q 2026 set;
    # the ten-digit form also fits should the source switch to it.
    psgc_code = models.CharField(max_length=10, unique=True)
    name = models.CharField(max_length=120)
    name_normalized = models.CharField(max_length=120, db_index=True)
    name_compact = models.CharField(max_length=120, db_index=True)
    # Name plus every parent, compacted: the database prefilter for a
    # keystroke lookup, so a query can match a parent without a join.
    search_compact = models.CharField(max_length=255, db_index=True)
    level = models.CharField(max_length=12, choices=Level.choices)
    city_name = models.CharField(max_length=120, blank=True)
    province_name = models.CharField(max_length=120, blank=True)
    region_name = models.CharField(max_length=120, blank=True)
    latitude = models.DecimalField(
        max_digits=9,
        decimal_places=6,
        null=True,
        blank=True,
    )
    longitude = models.DecimalField(
        max_digits=9,
        decimal_places=6,
        null=True,
        blank=True,
    )
    zip_code = models.CharField(max_length=4, blank=True)

    class Meta:
        ordering = ["name"]
        verbose_name = "Philippine place"
        verbose_name_plural = "Philippine places"

    @property
    def level_priority(self):
        return self.LEVEL_PRIORITY.get(self.level, len(self.LEVEL_PRIORITY))

    @property
    def parent_label(self):
        """The part after the comma: "Lucena City, Quezon"."""

        if self.level == self.Level.BARANGAY:
            parts = [self.city_name, self.province_name or self.region_name]
        elif self.level == self.Level.MUNICIPALITY:
            parts = [self.province_name or self.region_name]
        elif self.level == self.Level.PROVINCE:
            parts = [self.region_name]
        else:
            parts = []
        return ", ".join(part for part in parts if part)

    @property
    def label(self):
        """What the location field stores: "Market View, Lucena City, Quezon"."""

        parent = self.parent_label
        return f"{self.name}, {parent}" if parent else self.name

    def save(self, *args, **kwargs):
        """Keep the search columns in step with the stored names."""

        self.name_normalized = normalize(self.name)
        self.name_compact = compact(self.name)
        self.search_compact = compact(
            " ".join(
                part
                for part in (
                    self.city_name,
                    self.province_name,
                    self.region_name,
                    self.name,
                )
                if part
            )
        )
        super().save(*args, **kwargs)

    def __str__(self):
        return self.label


class PublicMarket(models.Model):
    """One public market from OpenStreetMap, shown for "Direct to market".

    A committed Overpass snapshot (``listings/data/public_markets.csv.gz``)
    loaded by ``python manage.py import_public_markets``. The listing form
    resolves the typed Location to a ``PhilippinePlace`` and then reads the
    nearest rows here, so no request waits on a third-party API.

    Data (c) OpenStreetMap contributors, available under the ODbL.
    """

    class OsmType(models.TextChoices):
        NODE = "node", "Node"
        WAY = "way", "Way"
        RELATION = "relation", "Relation"

    osm_type = models.CharField(max_length=8, choices=OsmType.choices)
    osm_id = models.BigIntegerField()
    name = models.CharField(max_length=120)
    latitude = models.DecimalField(max_digits=9, decimal_places=6)
    longitude = models.DecimalField(max_digits=9, decimal_places=6)
    city_name = models.CharField(max_length=120, blank=True)
    province_name = models.CharField(max_length=120, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name"]
        verbose_name = "public market"
        verbose_name_plural = "public markets"
        constraints = [
            models.UniqueConstraint(
                fields=["osm_type", "osm_id"],
                name="unique_public_market_element",
            ),
        ]
        indexes = [
            models.Index(
                fields=["latitude", "longitude"],
                name="public_market_location_idx",
            ),
        ]

    def __str__(self):
        return self.name


class ListingQuerySet(models.QuerySet):
    """Reusable listing filters and bulk-safe status transitions."""

    PUBLIC_STATUSES = ("active", "sold_out")

    def public(self):
        """Listings visible to everyone: public status, active seller."""

        return self.filter(
            status__in=self.PUBLIC_STATUSES,
            farmer__is_active=True,
        )

    def mark_sold_out(self):
        now = timezone.now()
        return self.update(
            status="sold_out",
            stock_quantity=Decimal("0"),
            sold_out_at=now,
            updated_at=now,
        )

    def mark_active(self, quantity=None):
        """Return a row to the market, keeping the status and stock in one write.

        The two constraints bite in opposite directions: a sold-out row must
        hold no stock and an active row needs some. Raising the stock and then
        changing the status would trip the sold-out rule, so both fields move
        in one statement. Without a quantity a zero stock becomes a single
        starting unit; with one, that amount is published instead.
        """

        now = timezone.now()
        if quantity is None:
            stock = Case(
                When(stock_quantity=0, then=Value(Decimal("1"))),
                default=F("stock_quantity"),
            )
        else:
            stock = Value(quantity)
        return self.update(
            status="active",
            stock_quantity=stock,
            sold_out_at=None,
            status_note="",
            updated_at=now,
        )


class Listing(models.Model):
    """Produce offered by a farmer, shaped after a marketplace listing."""

    objects = ListingQuerySet.as_manager()

    MAX_IMAGES = 5
    # Bound how much a single account can publish and how fast it can create.
    MAX_OPEN_LISTINGS = 25
    MAX_LISTINGS_PER_DAY = 10

    class Condition(models.TextChoices):
        FRESH = "fresh", "Fresh Harvest"
        RIPE = "ripe", "Ripe"
        BLEMISHED = "blemished", "Slightly Blemished"
        OVERRIPE = "overripe", "Overripe"
        PROCESSING = "processing", "For Processing"

    class Unit(models.TextChoices):
        KILOGRAM = "kg", "Kilogram (kg)"
        GRAM = "g", "Gram (g)"
        SACK = "sack", "Sack"
        PIECE = "piece", "Piece"
        BUNCH = "bunch", "Bunch"
        CRATE = "crate", "Crate"
        TRAY = "tray", "Tray"
        BOX = "box", "Box"
        LITER = "liter", "Liter"
        DOZEN = "dozen", "Dozen"

    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        ACTIVE = "active", "Active"
        SOLD_OUT = "sold_out", "Sold out"
        ARCHIVED = "archived", "Archived"
        # Set by the idle sweep, never by hand; the owner restores it.
        EXPIRED = "expired", "Expired"

    # Sequential IDs stay internal; random public IDs keep URLs non-guessable.
    public_id = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    farmer = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="listings",
    )
    category = models.ForeignKey(
        Category,
        on_delete=models.PROTECT,
        related_name="listings",
    )
    title = models.CharField(max_length=120)
    condition = models.CharField(
        max_length=20,
        choices=Condition.choices,
        default=Condition.FRESH,
    )
    description = models.TextField()
    # A free listing stores no price; the flag keeps that difference queryable.
    price = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        null=True,
        blank=True,
        validators=[MinValueValidator(Decimal("0.01"))],
        help_text="Price in PHP per unit. Leave empty for free listings.",
    )
    is_free = models.BooleanField(
        default=False,
        help_text="Free listings are shown separately from paid ones.",
    )
    unit = models.CharField(
        max_length=10,
        choices=Unit.choices,
        default=Unit.KILOGRAM,
    )
    stock_quantity = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        default=1,
        validators=[MinValueValidator(Decimal("0"))],
        help_text="Available stock in the selected unit.",
    )
    # The day the produce is ready ("Available from"), not the day the
    # listing was posted. Required: an incomplete listing is never published,
    # and rows saved before the field existed were backfilled from their
    # posting date.
    available_on = models.DateField(
        help_text="The day this produce is ready.",
    )
    bulk_order = models.BooleanField(
        default=False,
        help_text="Accept orders larger than the listed stock.",
    )
    # Legacy flag kept for rows created before the form collected a location
    # for every listing. The UI no longer reads or writes it.
    meetup = models.BooleanField(default=False)
    direct_to_market = models.BooleanField(default=False)
    # The public markets this produce is taken to. Blank at the database level
    # because rows saved before the choice existed (and memberships whose
    # snapshot market disappeared) must stay valid; ListingForm requires at
    # least one whenever direct_to_market is on.
    markets = models.ManyToManyField(
        PublicMarket,
        blank=True,
        related_name="listings",
        help_text="Public markets this produce is taken to.",
    )
    delivery = models.BooleanField(default=False)
    # The listing's one location. The column keeps its original name because
    # it already holds this text; the UI labels it "Location".
    meetup_location = models.CharField(max_length=255, blank=True)
    meetup_notes = models.TextField(blank=True)
    status = models.CharField(
        max_length=10,
        choices=Status.choices,
        default=Status.ACTIVE,
    )
    status_note = models.CharField(
        max_length=255,
        blank=True,
        help_text="Tell buyers when you expect to restock.",
    )
    # Kept for the future "notify likers when sold out" task.
    sold_out_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        # The id tiebreaker keeps pagination stable when two listings share a
        # timestamp, which is common in tests and bulk imports.
        ordering = ["-created_at", "-id"]
        indexes = [
            models.Index(
                fields=["category", "status", "-created_at"],
                name="listing_cat_status_created_idx",
            ),
            models.Index(
                fields=["status", "-created_at"],
                name="listing_status_created_idx",
            ),
            # The farmer dashboard lists one seller's listings newest first.
            models.Index(
                fields=["farmer", "-created_at"],
                name="listing_farmer_created_idx",
            ),
        ]
        constraints = [
            models.CheckConstraint(
                condition=(
                    models.Q(is_free=True, price__isnull=True)
                    | models.Q(is_free=False, price__isnull=False)
                ),
                name="listing_price_free_flag",
            ),
            models.CheckConstraint(
                condition=models.Q(stock_quantity__gte=0),
                name="listing_stock_non_negative",
            ),
            # Stock and status describe the same fact, so the database stops a
            # listing from claiming to be active with nothing left to sell, or
            # sold out while units remain.
            models.CheckConstraint(
                condition=~models.Q(
                    status="active",
                    stock_quantity=0,
                ),
                name="listing_active_requires_stock",
            ),
            models.CheckConstraint(
                condition=~models.Q(
                    status="sold_out",
                    stock_quantity__gt=0,
                ),
                name="listing_sold_out_has_no_stock",
            ),
            # sold_out_at records when selling stopped. An archived listing may
            # keep it (the planned like-notification job needs it); draft,
            # active, and expired listings must not claim a sold-out time.
            models.CheckConstraint(
                condition=(
                    models.Q(status="sold_out", sold_out_at__isnull=False)
                    | models.Q(status="archived")
                    |                     models.Q(
                        status__in=["draft", "active", "expired"],
                        sold_out_at__isnull=True,
                    )
                ),
                name="listing_sold_out_timestamp_consistent",
            ),
        ]

    @property
    def is_sold_out(self):
        """Single source of truth for the availability badge and stock line."""

        return self.status == self.Status.SOLD_OUT

    @property
    def is_public(self):
        return self.status in (self.Status.ACTIVE, self.Status.SOLD_OUT)

    @property
    def cover_image(self):
        """Return the first photo by position, using the prefetch cache."""

        images = list(self.images.all())
        return images[0] if images else None

    def clean(self):
        super().clean()

        errors = {}
        if self.is_free and self.price is not None:
            errors["price"] = "Free listings cannot have a price."
        if not self.is_free and self.price is None:
            errors["price"] = "Set a price or mark the listing as free."
        # Every listing states where buyers can get the produce, so a card
        # always has a location to show. Drafts are not exempt: the location
        # is core listing information, not a publishing extra.
        if not (self.meetup_location or "").strip():
            errors["meetup_location"] = "Add the listing location."
        if (
            self.status == self.Status.ACTIVE
            and self.stock_quantity == 0
        ):
            errors["stock_quantity"] = (
                "Active listings need available stock. Add stock or "
                "mark the listing sold out."
            )
        if errors:
            raise ValidationError(errors)

        # full_clean validates constraints after clean(), so the derived fields
        # must already agree with the status here as well as in save().
        self._sync_availability()

    def _sync_availability(self):
        """Align stock, sold-out time, and the restock note with status."""

        if self.status == self.Status.SOLD_OUT:
            self.stock_quantity = Decimal("0")
            if self.sold_out_at is None:
                self.sold_out_at = timezone.now()
        elif self.status in (
            self.Status.ACTIVE,
            self.Status.DRAFT,
            self.Status.EXPIRED,
        ):
            self.sold_out_at = None
            self.status_note = ""

    def save(self, *args, **kwargs):
        """Keep status, stock, sold-out time, note, and updated_at coherent.

        ``update_fields`` callers still get the derived fields added, so an
        ``auto_now`` timestamp or a cleared restock note is never skipped.
        Archived listings keep ``sold_out_at`` so the planned notification job
        can still see when they sold out.
        """

        update_fields = kwargs.get("update_fields")
        if update_fields is not None:
            update_fields = set(update_fields)
            kwargs["update_fields"] = update_fields

        transitions = update_fields is None or "status" in update_fields

        if transitions:
            # Sold out is the authoritative "nothing left" state.
            if (
                self.status == self.Status.SOLD_OUT
                and self.stock_quantity != 0
            ):
                self.stock_quantity = Decimal("0")
                if update_fields is not None:
                    update_fields.add("stock_quantity")

            if (
                self.status == self.Status.SOLD_OUT
                and self.sold_out_at is None
            ):
                self.sold_out_at = timezone.now()
                if update_fields is not None:
                    update_fields.add("sold_out_at")
            elif (
                self.status
                in (
                    self.Status.ACTIVE,
                    self.Status.DRAFT,
                    self.Status.EXPIRED,
                )
                and self.sold_out_at is not None
            ):
                self.sold_out_at = None
                if update_fields is not None:
                    update_fields.add("sold_out_at")
                # A restock note describes the previous sold-out window.
                if self.status_note:
                    self.status_note = ""
                    if update_fields is not None:
                        update_fields.add("status_note")

        # auto_now only persists when the field is written. An empty
        # update_fields stays an intentional no-op.
        if update_fields:
            update_fields.add("updated_at")

        super().save(*args, **kwargs)

    def __str__(self):
        return self.title


class SavedSearch(models.Model):
    """One visitor's filter set, kept so new matches can be pushed.

    The criteria mirror the browse page's query parameters. :meth:`matches`
    asks the same database questions browse asks, so a saved search cannot
    drift away from the page it was saved from.
    """

    class Pricing(models.TextChoices):
        FREE = "free", "Free"
        PAID = "paid", "Paid"

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="saved_searches",
    )
    query = models.CharField(max_length=100, blank=True)
    category = models.ForeignKey(
        Category,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="saved_searches",
    )
    condition = models.CharField(
        max_length=20,
        blank=True,
        choices=Listing.Condition.choices,
    )
    pricing = models.CharField(
        max_length=4,
        blank=True,
        choices=Pricing.choices,
    )
    location = models.CharField(max_length=255, blank=True)
    min_price = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        null=True,
        blank=True,
        validators=[MinValueValidator(Decimal("0"))],
    )
    max_price = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        null=True,
        blank=True,
        validators=[MinValueValidator(Decimal("0"))],
    )
    created_at = models.DateTimeField(auto_now_add=True)
    # Each publish scans every saved search, so one account must not be able
    # to make that scan unbounded. Fifty is far above normal use.
    MAX_PER_USER = 50

    class Meta:
        ordering = ["-created_at", "-id"]
        indexes = [
            models.Index(
                fields=["user", "-created_at"],
                name="saved_search_user_idx",
            ),
        ]

    def clean(self):
        super().clean()
        has_filter = (
            bool(self.query)
            or self.category_id is not None
            or bool(self.condition)
            or bool(self.pricing)
            or bool(self.location)
            or self.min_price is not None
            or self.max_price is not None
        )
        # An empty save would match every new listing and turn the feature
        # into a firehose, so at least one criterion is required.
        if not has_filter:
            raise ValidationError("Choose at least one filter to save.")
        if (
            self.min_price is not None
            and self.max_price is not None
            and self.min_price > self.max_price
        ):
            raise ValidationError(
                {"max_price": "Maximum price cannot be below the minimum."}
            )

    @property
    def label(self):
        """A short name for the alert, derived from its strongest filter."""

        if self.query:
            return self.query
        if self.category_id:
            return self.category.name
        if self.condition:
            return self.get_condition_display()
        if self.location:
            return self.location
        if self.pricing:
            return self.get_pricing_display()
        if self.max_price is not None:
            return f"Up to ₱{self.max_price:.2f}"
        if self.min_price is not None:
            return f"From ₱{self.min_price:.2f}"
        return "All produce"

    @property
    def criteria(self):
        """The filters as display strings, for the saved-searches page."""

        parts = []
        if self.query:
            parts.append(f"“{self.query}”")
        if self.category_id:
            parts.append(self.category.name)
        if self.condition:
            parts.append(self.get_condition_display())
        if self.pricing:
            parts.append(self.get_pricing_display())
        if self.location:
            parts.append(self.location)
        if self.min_price is not None:
            parts.append(f"from ₱{self.min_price:.2f}")
        if self.max_price is not None:
            parts.append(f"up to ₱{self.max_price:.2f}")
        return parts

    def filter_queryset(self, queryset=None):
        """Apply every saved criterion to a listing queryset.

        Search words use the browse page's rule (every word must appear in a
        searchable column); the rest are the same equality and range filters
        browse applies. A price range never matches a free listing, whose
        price is NULL.
        """

        matches = Listing.objects.all() if queryset is None else queryset
        for term in self.query.split():
            matches = matches.filter(
                models.Q(title__icontains=term)
                | models.Q(description__icontains=term)
                | models.Q(category__name__icontains=term)
                | models.Q(farmer__profile__display_name__icontains=term)
            )
        if self.category_id:
            matches = matches.filter(category_id=self.category_id)
        if self.condition:
            matches = matches.filter(condition=self.condition)
        if self.pricing == self.Pricing.FREE:
            matches = matches.filter(is_free=True)
        elif self.pricing == self.Pricing.PAID:
            matches = matches.filter(is_free=False)
        if self.location:
            matches = matches.filter(meetup_location__icontains=self.location)
        if self.min_price is not None:
            matches = matches.filter(price__gte=self.min_price)
        if self.max_price is not None:
            matches = matches.filter(price__lte=self.max_price)
        return matches

    def matches(self, listing):
        """Whether one listing satisfies every saved criterion."""

        return self.filter_queryset(Listing.objects.filter(pk=listing.pk)).exists()

    def public_matches(self):
        """The market's answer to this search right now.

        The landing page's chip counts only public rows, so a sold, archived
        or expired listing cannot inflate a saved search the visitor cannot
        open.
        """

        return self.filter_queryset(Listing.objects.public())

    def __str__(self):
        return f"{self.label} for {self.user}"


def listing_image_upload_path(instance, filename):
    """Random names keep one upload from replacing another on any storage."""

    suffix = Path(filename).suffix.lower()
    return f"listings/{instance.listing.public_id}/{uuid.uuid4().hex}{suffix}"


class ListingImage(models.Model):
    listing = models.ForeignKey(
        Listing,
        on_delete=models.CASCADE,
        related_name="images",
    )
    image = models.ImageField(upload_to=listing_image_upload_path)
    # Card-sized copy built from the scrubbed upload. Rows stored before
    # thumbnails existed leave this empty and templates fall back to `image`.
    thumbnail = models.ImageField(
        upload_to=listing_image_upload_path,
        blank=True,
        editable=False,
    )
    position = models.PositiveSmallIntegerField(default=0)
    alt_text = models.CharField(max_length=200, blank=True)

    class Meta:
        ordering = ["position", "id"]

    def clean(self):
        super().clean()
        if not self.listing_id:
            return
        others = (
            ListingImage.objects.filter(listing_id=self.listing_id)
            .exclude(pk=self.pk)
            .count()
        )
        if others >= self.listing.MAX_IMAGES:
            raise ValidationError(
                f"A listing can have at most {self.listing.MAX_IMAGES} photos."
            )

    def save(self, *args, **kwargs):
        if self.image and not self.thumbnail:
            self._build_thumbnail()
        super().save(*args, **kwargs)

    def _build_thumbnail(self):
        """Store the card copy; a failure leaves the full photo in use."""

        from config.images import make_thumbnail

        try:
            self.image.seek(0)
            try:
                data = self.image.read()
            finally:
                self.image.seek(0)
            self.thumbnail = make_thumbnail(data)
        except Exception:
            logger.exception(
                "Could not build a thumbnail for listing photo %s",
                self.image.name,
            )

    def __str__(self):
        return f"{self.listing.title} photo {self.position}"


@receiver(post_delete, sender=ListingImage)
def delete_listing_image_file(sender, instance, **kwargs):
    """Remove the stored objects only after the row deletion commits."""

    storage = instance.image.storage
    names = [instance.image.name]
    if instance.thumbnail:
        names.append(instance.thumbnail.name)
    for name in names:
        if not name:
            continue
        transaction.on_commit(
            lambda name=name: storage.delete(name),
            robust=True,
        )


class ListingLike(models.Model):
    """A buyer's saved/favorite listing."""

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="listing_likes",
    )
    listing = models.ForeignKey(
        Listing,
        on_delete=models.CASCADE,
        related_name="likes",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["user", "listing"],
                name="unique_listing_like",
            ),
        ]

    def __str__(self):
        return f"{self.user} likes {self.listing}"


class ListingCreationEvent(models.Model):
    """Immutable creation log so deleting a listing does not reset the daily cap."""

    farmer = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="listing_creation_events",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [
            models.Index(
                fields=["farmer", "-created_at"],
                name="listing_creation_farmer_idx",
            ),
        ]

    def __str__(self):
        return f"{self.farmer} created listing at {self.created_at}"


@receiver(post_save, sender=Listing)
def record_listing_creation(sender, instance, created, **kwargs):
    """Record every new listing creation for rolling 24-hour rate limiting."""

    if created:
        ListingCreationEvent.objects.create(farmer=instance.farmer)

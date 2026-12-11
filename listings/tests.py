import io
import json
import shutil
import tempfile
import time
import urllib.error
import uuid
import warnings
from datetime import timedelta
from decimal import Decimal
from io import StringIO
from pathlib import Path
from unittest import mock
from urllib.parse import urlencode

from allauth.mfa.totp.internal.auth import TOTP
from django.conf import settings
from django.core import mail
from django.core.exceptions import ValidationError
from django.core.files.storage import storages
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import IntegrityError, connection, transaction
from django.db.models import ProtectedError
from django.test import TestCase, override_settings
from django.utils import timezone, translation
from django.utils.translation import ngettext
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone
from PIL import Image

from accounts.models import Follow, Profile, User
from chat.models import Conversation, Offer
from config.tests import flash_stack_state
from notifications.models import Notification, NotificationDelivery
from notifications.services import notify_saved_search_matches
from pricing.services import snapshot

from .category_data import iter_categories
from .forms import ListingForm, SavedSearchForm
from .demo_photos import title_matches
from .management.commands import fetch_category_photos
from .management.commands.fetch_category_photos import clean_name
from .management.commands import import_public_markets as import_markets
from .models import (
    Category,
    Listing,
    ListingCreationEvent,
    ListingImage,
    ListingLike,
    PhilippinePlace,
    PublicMarket,
    SavedSearch,
)
from .templatetags.listing_filters import age_since
from .views import LISTINGS_PER_PAGE, SEARCH_QUERY_MAX_LENGTH


def image_bytes():
    buffer = io.BytesIO()
    Image.new("RGB", (20, 20), "green").save(buffer, format="PNG")
    return buffer.getvalue()


def enable_totp(user):
    """Staff accounts need a second factor before the admin stays reachable."""

    return TOTP.activate(user, "JBSWY3DPEHPK3PXP").instance


def uploaded_image(filename="photo.png"):
    return SimpleUploadedFile(
        filename,
        image_bytes(),
        content_type="image/png",
    )


def gps_jpeg_bytes():
    """A sideways JPEG carrying GPS coordinates in EXIF."""

    exif = Image.Exif()
    exif[0x0112] = 6  # Rotate 90 degrees clockwise when displayed.
    gps = exif.get_ifd(0x8825)
    gps[1] = "N"
    gps[2] = (14.0, 35.0, 0.0)
    gps[3] = "E"
    gps[4] = (120.0, 58.0, 0.0)
    buffer = io.BytesIO()
    Image.new("RGB", (20, 10), "green").save(buffer, format="JPEG", exif=exif)
    return buffer.getvalue()


def create_farmer(username="farmer"):
    user = User.objects.create_user(
        username,
        email=f"{username}@example.com",
        password="temporary-pass-1",
    )
    user.profile.role = Profile.Role.FARMER
    user.profile.save(update_fields=["role"])
    return user


class CategoryTests(TestCase):
    def test_slug_is_generated_from_name(self):
        category = Category.objects.create(name="Dragon Fruit")

        self.assertEqual(category.slug, "dragon-fruit")
        self.assertEqual(str(category), "Dragon Fruit")

    def test_colliding_slug_gets_a_suffix(self):
        first = Category.objects.create(name="Rice Special")
        second = Category.objects.create(name="Rice  Special!")

        self.assertEqual(first.slug, "rice-special")
        self.assertEqual(second.slug, "rice-special-2")

    def test_name_without_letters_is_rejected(self):
        with self.assertRaises(ValidationError):
            Category.objects.create(name="!!!")

    def test_seeded_categories_are_available(self):
        self.assertTrue(Category.objects.filter(slug="rice").exists())
        self.assertTrue(Category.objects.filter(slug="tomato").exists())

    def test_new_categories_get_a_url_safe_public_id(self):
        category = Category.objects.create(name="Admin Added Produce")

        self.assertRegex(category.public_id, r"^[A-Za-z0-9_-]{8,16}$")
        self.assertNotEqual(category.public_id, str(category.pk))

    def test_a_category_cannot_be_its_own_parent(self):
        category = Category.objects.create(name="Self Parent Produce")
        category.parent = category

        with self.assertRaises(ValidationError):
            category.full_clean()

    def test_a_subcategory_cannot_have_children(self):
        parent = Category.objects.create(name="Root Produce")
        child = Category.objects.create(name="Root Leaf", parent=parent)
        grandchild = Category(name="Root Leaf Extra", parent=child)

        with self.assertRaises(ValidationError):
            grandchild.full_clean()


class CategoryTaxonomyTests(TestCase):
    def test_identifiers_are_unique_and_url_safe(self):
        specs = [child or parent for parent, child in iter_categories()]
        ids = [spec["id"] for spec in specs]
        slugs = [spec["slug"] for spec in specs]

        self.assertEqual(len(ids), len(set(ids)))
        self.assertEqual(len(slugs), len(set(slugs)))
        for value in ids:
            self.assertRegex(value, r"^[A-Za-z0-9_-]{8,16}$")
        for value in slugs:
            self.assertRegex(value, r"^[a-z0-9]+(?:-[a-z0-9]+)*$")

    def test_seed_matches_the_taxonomy_module(self):
        categories = list(Category.objects.all())
        specs = [child or parent for parent, child in iter_categories()]

        # No leftover placeholder rows from the pre-taxonomy seed.
        self.assertEqual(len(categories), len(specs))

        by_public_id = {category.public_id: category for category in categories}
        pk_by_public_id = {
            category.public_id: category.pk for category in categories
        }

        for parent_spec, child_spec in iter_categories():
            spec = child_spec or parent_spec
            with self.subTest(category=spec["slug"]):
                category = by_public_id[spec["id"]]
                self.assertEqual(category.name, spec["name"])
                self.assertEqual(category.slug, spec["slug"])
                expected_parent = (
                    pk_by_public_id[parent_spec["id"]]
                    if child_spec is not None
                    else None
                )
                self.assertEqual(category.parent_id, expected_parent)

    def test_taxonomy_is_exactly_two_levels(self):
        for parent, child in iter_categories():
            self.assertIsNotNone(parent["id"])
            if child is not None:
                self.assertIn(child, parent["children"])

        for category in Category.objects.exclude(parent=None).select_related(
            "parent"
        ):
            self.assertIsNone(category.parent.parent_id)

    def test_display_names_translate_only_uncommon_english(self):
        names = {
            category.slug: category.name for category in Category.objects.all()
        }

        # Everyday English market words stand alone.
        for slug in ("tomato", "rice", "animal-feed", "poultry", "fish"):
            with self.subTest(slug=slug):
                self.assertNotIn("(", names[slug])

        # An English name locals rarely use keeps the market word.
        self.assertEqual(names["bitter-melon"], "Bitter Melon (Ampalaya)")
        self.assertEqual(names["water-spinach"], "Water Spinach (Kangkong)")
        self.assertEqual(names["round-scad"], "Round Scad (Galunggong)")


class CategoryIndexTests(TestCase):
    def test_index_lists_parents_and_subcategories(self):
        response = self.client.get(reverse("category_index"))

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "listings/categories.html")
        self.assertContains(response, "All categories")
        self.assertContains(response, "Vegetables")
        self.assertContains(response, "Tomato")
        self.assertContains(response, 'id="category-search"')
        self.assertContains(response, "data-category-group")

    def test_index_exposes_tagalog_names_to_client_search(self):
        response = self.client.get(reverse("category_index"))

        self.assertContains(
            response,
            'data-search="Bitter Melon (Ampalaya)"',
        )

    def test_index_links_to_category_pages(self):
        response = self.client.get(reverse("category_index"))
        vegetables = Category.objects.get(slug="vegetables")
        bitter_melon = Category.objects.get(slug="bitter-melon")

        self.assertContains(
            response,
            reverse(
                "category_detail",
                args=[vegetables.public_id, vegetables.slug],
            ),
        )
        self.assertContains(
            response,
            reverse(
                "category_detail",
                args=[bitter_melon.public_id, bitter_melon.slug],
            ),
        )

    def test_a_parent_category_shows_its_photograph(self):
        media_root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, media_root, ignore_errors=True)
        with override_settings(MEDIA_ROOT=media_root):
            vegetables = Category.objects.get(slug="vegetables")
            vegetables.icon = SimpleUploadedFile(
                "vegetables.jpg", image_bytes(), content_type="image/jpeg"
            )
            vegetables.save()

            response = self.client.get(reverse("category_index"))

            self.assertContains(response, 'data-category-icon="photo"')
            self.assertContains(response, vegetables.icon.url)

    def test_a_parent_without_a_photograph_keeps_its_monogram(self):
        # The tile is additive: a category added before its photo exists still
        # reads, and a clone that never ran the fetch command is not broken.
        response = self.client.get(reverse("category_index"))

        self.assertContains(response, 'data-category-icon="monogram"')


class ListingModelTests(TestCase):
    def setUp(self):
        self.farmer = create_farmer()
        self.category = Category.objects.create(name="Test Produce")

    def make_listing(self, **overrides):
        data = {
            "farmer": self.farmer,
            "category": self.category,
            "title": "Test tomatoes",
            "description": "Fresh from the farm.",
            "price": Decimal("120.00"),
            "unit": Listing.Unit.KILOGRAM,
            "stock_quantity": Decimal("25.00"),
            "available_on": "2026-12-01",
            "meetup_location": "Public market",
        }
        data.update(overrides)
        return Listing(**data)

    def test_defaults_and_public_id(self):
        listing = self.make_listing()
        listing.save()

        self.assertIsInstance(listing.public_id, uuid.UUID)
        self.assertEqual(listing.status, Listing.Status.ACTIVE)
        self.assertEqual(listing.condition, Listing.Condition.FRESH)
        self.assertEqual(listing.unit, Listing.Unit.KILOGRAM)
        self.assertFalse(listing.is_free)
        self.assertFalse(listing.bulk_order)
        self.assertEqual(str(listing), "Test tomatoes")

    def test_mark_active_raises_zero_stock_in_the_same_statement(self):
        # save() clears the stock of a sold-out row, so this is the shape the
        # constraint allows and the shape the dashboard reopens.
        listing = self.make_listing(status=Listing.Status.SOLD_OUT)
        listing.save()

        Listing.objects.filter(pk=listing.pk).mark_active()

        listing.refresh_from_db()
        self.assertEqual(listing.status, Listing.Status.ACTIVE)
        self.assertEqual(listing.stock_quantity, Decimal("1"))
        self.assertIsNone(listing.sold_out_at)

    def test_mark_active_keeps_the_stock_it_already_has(self):
        listing = self.make_listing()
        listing.save()

        Listing.objects.filter(pk=listing.pk).mark_active()

        listing.refresh_from_db()
        self.assertEqual(listing.stock_quantity, Decimal("25.00"))

    def test_public_ids_are_unique(self):
        first = self.make_listing(title="Tomatoes")
        first.save()
        second = self.make_listing(title="Eggplants")
        second.save()

        self.assertNotEqual(first.public_id, second.public_id)

    def test_valid_listing_passes_full_clean(self):
        self.make_listing().full_clean()

    def test_paid_listing_requires_price(self):
        with self.assertRaises(ValidationError):
            self.make_listing(price=None).full_clean()

    def test_free_listing_rejects_price(self):
        with self.assertRaises(ValidationError):
            self.make_listing(is_free=True).full_clean()

    def test_free_listing_without_price_is_valid(self):
        self.make_listing(is_free=True, price=None).full_clean()

    def test_listing_requires_a_location(self):
        with self.assertRaises(ValidationError) as exc:
            self.make_listing(meetup_location="").full_clean()

        self.assertIn("meetup_location", exc.exception.error_dict)

    def test_listing_with_a_location_is_valid(self):
        self.make_listing(meetup_location="Quezon City").full_clean()

    def test_negative_stock_is_rejected(self):
        with self.assertRaises(ValidationError):
            self.make_listing(stock_quantity=Decimal("-1")).full_clean()

    def test_active_listing_requires_stock(self):
        with self.assertRaisesMessage(
            ValidationError,
            "Active listings need available stock",
        ):
            self.make_listing(stock_quantity=Decimal("0")).full_clean()

    def test_draft_and_archived_listings_allow_zero_stock(self):
        for status in (Listing.Status.DRAFT, Listing.Status.ARCHIVED):
            with self.subTest(status=status):
                self.make_listing(
                    status=status,
                    stock_quantity=Decimal("0"),
                ).full_clean()

    def test_marking_sold_out_clears_stock(self):
        listing = self.make_listing(
            status=Listing.Status.SOLD_OUT,
            stock_quantity=Decimal("25"),
        )

        listing.full_clean()
        listing.save()

        self.assertEqual(listing.stock_quantity, Decimal("0"))
        self.assertIsNotNone(listing.sold_out_at)

    def test_database_rejects_active_listing_without_stock(self):
        listing = self.make_listing(status=Listing.Status.DRAFT)
        listing.save()

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Listing.objects.filter(pk=listing.pk).update(
                    status=Listing.Status.ACTIVE,
                    stock_quantity=Decimal("0"),
                )

    def test_database_rejects_sold_out_listing_with_stock(self):
        listing = self.make_listing()
        listing.save()

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Listing.objects.filter(pk=listing.pk).update(
                    status=Listing.Status.SOLD_OUT,
                    stock_quantity=Decimal("25"),
                )

    def test_database_enforces_sold_out_timestamp_consistency(self):
        listing = self.make_listing()
        listing.save()

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Listing.objects.filter(pk=listing.pk).update(
                    sold_out_at=timezone.now(),
                )

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Listing.objects.filter(pk=listing.pk).update(
                    status=Listing.Status.SOLD_OUT,
                    stock_quantity=Decimal("0"),
                    sold_out_at=None,
                )

    def test_shared_timestamps_order_by_id_as_a_tiebreaker(self):
        older_id = self.make_listing(title="Shared timestamp older")
        older_id.save()
        newer_id = self.make_listing(title="Shared timestamp newer")
        newer_id.save()
        shared = timezone.now()
        Listing.objects.filter(pk__in=[older_id.pk, newer_id.pk]).update(
            created_at=shared
        )

        ordered = list(
            Listing.objects.filter(pk__in=[older_id.pk, newer_id.pk])
        )

        self.assertEqual(
            [listing.pk for listing in ordered],
            [newer_id.pk, older_id.pk],
        )

    def test_relisting_clears_sold_out_timestamp(self):
        listing = self.make_listing(status=Listing.Status.SOLD_OUT)
        listing.save()
        sold_out_at = listing.sold_out_at

        listing.status = Listing.Status.ACTIVE
        # Relisting needs stock. A status-only save would keep the cleared
        # counter at zero and trip the active-requires-stock constraint.
        listing.stock_quantity = Decimal("25.00")
        listing.save(update_fields=["status", "stock_quantity"])
        listing.refresh_from_db()

        self.assertIsNotNone(sold_out_at)
        self.assertIsNone(listing.sold_out_at)

    def test_sold_out_timestamp_survives_other_edits(self):
        listing = self.make_listing(status=Listing.Status.SOLD_OUT)
        listing.save()
        sold_out_at = listing.sold_out_at

        listing.title = "Renamed tomatoes"
        listing.save()
        listing.refresh_from_db()

        self.assertEqual(listing.sold_out_at, sold_out_at)

    def test_status_change_is_ignored_when_update_fields_excludes_status(self):
        listing = self.make_listing()
        listing.save()
        listing.status = Listing.Status.SOLD_OUT

        listing.save(update_fields=["title"])
        listing.refresh_from_db()

        self.assertEqual(listing.status, Listing.Status.ACTIVE)
        self.assertIsNone(listing.sold_out_at)

    def test_iterator_update_fields_persists_title_without_status_transition(self):
        listing = self.make_listing()
        listing.save()
        listing.title = "Renamed tomatoes"
        listing.status = Listing.Status.SOLD_OUT

        listing.save(update_fields=iter(["title"]))
        self.assertIsNone(listing.sold_out_at)
        listing.refresh_from_db()

        self.assertEqual(listing.title, "Renamed tomatoes")
        self.assertEqual(listing.status, Listing.Status.ACTIVE)
        self.assertIsNone(listing.sold_out_at)

    def test_empty_update_fields_does_not_write_sold_out_timestamp(self):
        listing = self.make_listing()
        listing.save()
        listing.status = Listing.Status.SOLD_OUT

        listing.save(update_fields=[])
        listing.refresh_from_db()

        self.assertEqual(listing.status, Listing.Status.ACTIVE)
        self.assertIsNone(listing.sold_out_at)

    def test_newest_listing_is_first(self):
        older = self.make_listing(title="Older")
        older.save()
        newer = self.make_listing(title="Newer")
        newer.save()
        Listing.objects.filter(pk=older.pk).update(
            created_at=timezone.now() - timedelta(days=1)
        )

        self.assertEqual(list(Listing.objects.all()), [newer, older])

    def test_category_with_listings_cannot_be_deleted(self):
        self.make_listing().save()

        with self.assertRaises(ProtectedError):
            self.category.delete()


@override_settings(
    STORAGES={
        "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
        "staticfiles": {
            "BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"
        },
    }
)


class CategoryDetailTests(TestCase):
    def setUp(self):
        self.media_root = tempfile.mkdtemp()
        media_override = override_settings(MEDIA_ROOT=self.media_root)
        media_override.enable()
        self.addCleanup(media_override.disable)
        self.addCleanup(shutil.rmtree, self.media_root, ignore_errors=True)

        self.farmer = create_farmer("category-farmer")
        self.vegetables = Category.objects.get(slug="vegetables")
        self.tomato = Category.objects.get(slug="tomato")
        self.okra = Category.objects.get(slug="okra")
        self.cucumber = Category.objects.get(slug="cucumber")

        self.tomato_listing = self.make_listing("Ripe tomatoes", self.tomato)
        self.okra_listing = self.make_listing("Tender okra", self.okra)
        self.draft = self.make_listing(
            "Draft tomatoes",
            self.tomato,
            status=Listing.Status.DRAFT,
        )

    def make_listing(self, title, category, **overrides):
        data = {
            "farmer": self.farmer,
            "category": category,
            "title": title,
            "description": "Fresh from the farm.",
            "price": Decimal("100.00"),
            "stock_quantity": Decimal("10"),
            "available_on": "2026-12-01",
        }
        data.update(overrides)
        return Listing.objects.create(**data)

    def detail_url(self, category, slug=None):
        return reverse(
            "category_detail",
            args=[category.public_id, slug or category.slug],
        )

    def test_category_page_uses_the_shared_template(self):
        response = self.client.get(self.detail_url(self.tomato))

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "listings/category_detail.html")
        self.assertContains(response, "Tomato")
        self.assertContains(response, self.tomato_listing.title)
        self.assertContains(response, "1 product<")

    def test_category_url_is_built_from_the_public_id(self):
        self.assertEqual(
            self.detail_url(self.tomato),
            f"/categories/{self.tomato.public_id}/{self.tomato.slug}/",
        )

        # The numeric primary key is not a category URL.
        response = self.client.get(
            f"/categories/{self.tomato.pk}/{self.tomato.slug}/",
            follow=True,
        )

        self.assertRedirects(response, reverse("category_index"))
        self.assertContains(response, "That category could not be found.")

    def test_subcategory_page_lists_only_its_own_products(self):
        response = self.client.get(self.detail_url(self.okra))

        self.assertContains(response, self.okra_listing.title)
        self.assertNotContains(response, self.tomato_listing.title)
        self.assertNotContains(response, self.draft.title)

    def test_parent_page_counts_and_lists_all_subcategories(self):
        response = self.client.get(self.detail_url(self.vegetables))

        self.assertContains(response, self.tomato_listing.title)
        self.assertContains(response, self.okra_listing.title)
        self.assertContains(response, "2 products")
        self.assertNotContains(response, self.draft.title)

    def test_empty_category_still_reports_zero_products(self):
        response = self.client.get(self.detail_url(self.cucumber))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "0 products")
        self.assertContains(response, "No products in Cucumber yet.")

    def test_wrong_slug_redirects_to_the_canonical_url(self):
        response = self.client.get(
            reverse(
                "category_detail",
                args=[self.tomato.public_id, "not-the-slug"],
            )
        )

        self.assertRedirects(
            response,
            self.detail_url(self.tomato),
            fetch_redirect_response=False,
        )

    def test_missing_slug_redirects_to_the_canonical_url(self):
        response = self.client.get(
            reverse("category_detail_bare", args=[self.tomato.public_id])
        )

        self.assertRedirects(
            response,
            self.detail_url(self.tomato),
            fetch_redirect_response=False,
        )

    def test_unknown_id_redirects_to_the_index_with_a_message(self):
        response = self.client.get(
            reverse("category_detail", args=["not-a-real-id", "tomato"]),
            follow=True,
        )

        self.assertRedirects(response, reverse("category_index"))
        self.assertTemplateUsed(response, "listings/categories.html")
        self.assertContains(response, "That category could not be found.")

    def test_anonymous_visitors_can_open_category_pages(self):
        response = self.client.get(self.detail_url(self.vegetables))

        self.assertEqual(response.status_code, 200)

    def test_a_filter_narrows_within_the_category(self):
        cheap = self.make_listing(
            "Cheap tomatoes", self.tomato, price=Decimal("20.00")
        )

        response = self.client.get(
            self.detail_url(self.tomato), {"max_price": "50"}
        )

        self.assertContains(response, cheap.title)
        self.assertNotContains(response, self.tomato_listing.title)
        # A sibling category's product never appears, filter or not.
        self.assertNotContains(response, self.okra_listing.title)

    def test_a_condition_filter_applies_here_too(self):
        response = self.client.get(
            self.detail_url(self.tomato), {"condition": "overripe"}
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["selected_condition"], "overripe")
        self.assertEqual(list(response.context["listings"]), [])

    def test_sorting_keeps_the_category(self):
        self.make_listing("Cheap tomatoes", self.tomato, price=Decimal("20.00"))

        response = self.client.get(
            self.detail_url(self.tomato), {"sort": "price"}
        )

        rows = list(response.context["listings"])
        self.assertEqual(rows[0].title, "Cheap tomatoes")
        self.assertEqual({row.category_id for row in rows}, {self.tomato.pk})

    def test_the_strip_lists_the_children_on_a_parent_page(self):
        response = self.client.get(self.detail_url(self.vegetables))

        tiles = [tile["category"] for tile in response.context["strip_tiles"]]
        self.assertIn(self.tomato, tiles)
        self.assertTrue(response.context["strip_all"]["current"])
        self.assertContains(response, "Subcategories")

    def test_a_subcategory_strip_marks_itself(self):
        response = self.client.get(self.detail_url(self.okra))

        current = [
            tile["category"]
            for tile in response.context["strip_tiles"]
            if tile["current"]
        ]
        self.assertEqual(current, [self.okra])
        self.assertFalse(response.context["strip_all"]["current"])
        self.assertIn(
            f"/categories/{self.vegetables.public_id}/",
            response.context["strip_all"]["url"],
        )

    def test_a_category_without_children_has_no_strip(self):
        # A subcategory always has siblings to show; the empty row is a
        # parent that no child points at.
        lonely = Category.objects.create(name="Lonely", slug="lonely")

        response = self.client.get(self.detail_url(lonely))

        self.assertEqual(response.context["strip_tiles"], [])
        self.assertNotContains(response, "Subcategories")

    def test_the_category_links_carry_the_filters(self):
        response = self.client.get(
            self.detail_url(self.okra), {"max_price": "50"}
        )

        urls = [item["url"] for item in response.context["menu_categories"]]
        self.assertTrue(urls)
        self.assertTrue(all("max_price=50" in url for url in urls))

    def test_the_category_menu_is_a_centred_dialog(self):
        # A list of every parent category does not fit a dropdown inside the
        # filter bar, so the control opens a dialog like every other popup.
        response = self.client.get(self.detail_url(self.okra))

        self.assertContains(response, 'class="menu-dialog"')
        self.assertContains(response, 'aria-controls="category-menu"')
        self.assertContains(response, "data-close-category-menu")

    def test_the_sheet_has_no_category_row_here(self):
        response = self.client.get(self.detail_url(self.tomato))

        self.assertNotContains(response, 'id="filter-category"')

    def test_the_page_answers_the_instant_search_fragment(self):
        response = self.client.get(
            self.detail_url(self.tomato), HTTP_X_LISTINGS_FRAGMENT="1"
        )

        self.assertTemplateUsed(response, "listings/_results.html")
        self.assertNotContains(response, "<html")


class ListingImageTests(TestCase):
    def setUp(self):
        self.farmer = create_farmer()
        self.category = Category.objects.create(name="Test Produce")
        self.listing = Listing.objects.create(
            available_on="2026-12-01",
            farmer=self.farmer,
            category=self.category,
            title="Test tomatoes",
            description="Fresh from the farm.",
            price=Decimal("120.00"),
        )
        self.media_root = tempfile.mkdtemp()
        self.media_override = override_settings(MEDIA_ROOT=self.media_root)
        self.media_override.enable()
        self.addCleanup(self.media_override.disable)
        self.addCleanup(shutil.rmtree, self.media_root, ignore_errors=True)

    def upload(self, filename="tomatoes.png", position=0):
        return ListingImage.objects.create(
            listing=self.listing,
            position=position,
            image=SimpleUploadedFile(
                filename,
                image_bytes(),
                content_type="image/png",
            ),
        )

    def test_upload_path_uses_public_id_and_random_name(self):
        image = self.upload()

        self.assertTrue(
            image.image.name.startswith(f"listings/{self.listing.public_id}/")
        )
        self.assertTrue(image.image.name.endswith(".png"))

    def test_two_uploads_with_same_name_do_not_collide(self):
        first = self.upload(filename="tomatoes.png")
        second = self.upload(filename="tomatoes.png")

        self.assertNotEqual(first.image.name, second.image.name)

    def test_images_are_ordered_by_position(self):
        second = self.upload(filename="second.png", position=1)
        first = self.upload(filename="first.png", position=0)

        self.assertEqual(list(self.listing.images.all()), [first, second])

    def test_cover_image_uses_first_position(self):
        self.upload(filename="second.png", position=1)
        first = self.upload(filename="first.png", position=0)

        self.assertEqual(self.listing.cover_image, first)

    def test_deleting_image_removes_file_after_commit(self):
        image = self.upload()
        storage = image.image.storage
        name = image.image.name

        with self.captureOnCommitCallbacks(execute=True):
            image.delete()

        self.assertFalse(storage.exists(name))
        self.assertFalse(storage.exists(image.thumbnail.name))

    def test_deleting_listing_removes_cascaded_image_files(self):
        image = self.upload()
        storage = image.image.storage
        name = image.image.name

        with self.captureOnCommitCallbacks(execute=True):
            self.listing.delete()

        self.assertFalse(storage.exists(name))

    def test_failed_file_cleanup_allows_later_cleanup_callbacks(self):
        first = self.upload(filename="first.png")
        second = self.upload(filename="second.png")
        storage = first.image.storage
        # Each photo owns the original and its card thumbnail.
        first_files = [first.image.name, first.thumbnail.name]
        second_files = [second.image.name, second.thumbnail.name]
        delete = storage.delete

        def delete_with_failure(name):
            if name == first_files[0]:
                raise OSError("Storage unavailable")
            delete(name)

        with mock.patch.object(
            storage, "delete", side_effect=delete_with_failure
        ) as mocked_delete:
            with self.assertLogs("django.test", level="ERROR"):
                with self.captureOnCommitCallbacks(execute=True):
                    first.delete()
                    second.delete()

        self.assertEqual(
            mocked_delete.call_args_list,
            [mock.call(name) for name in (*first_files, *second_files)],
        )
        self.assertFalse(ListingImage.objects.exists())
        # Only the one failing delete is left behind.
        self.assertTrue(storage.exists(first_files[0]))
        self.assertFalse(storage.exists(first_files[1]))
        self.assertFalse(storage.exists(second_files[0]))
        self.assertFalse(storage.exists(second_files[1]))

    def test_rollback_keeps_image_file(self):
        image = self.upload()
        storage = image.image.storage
        name = image.image.name

        with self.assertRaises(RuntimeError):
            with transaction.atomic():
                image.delete()
                raise RuntimeError("change rejected")

        self.assertTrue(storage.exists(name))


@override_settings(
    STORAGES={
        "default": {"BACKEND": "django.core.files.storage.InMemoryStorage"},
        "staticfiles": {
            "BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"
        },
    }
)
class ListingImageStorageTests(TestCase):
    """Listings must work without local disk, as on Supabase Storage."""

    def setUp(self):
        self.farmer = create_farmer("storage-farmer")
        self.category = Category.objects.create(name="Storage Produce")
        self.listing = Listing.objects.create(
            available_on="2026-12-01",
            farmer=self.farmer,
            category=self.category,
            title="Stored tomatoes",
            description="Fresh from the farm.",
            price=Decimal("120.00"),
        )

    def test_image_round_trips_through_default_storage(self):
        image = ListingImage.objects.create(
            listing=self.listing,
            image=uploaded_image("stored.png"),
        )
        storage = storages["default"]

        self.assertEqual(type(storage).__name__, "InMemoryStorage")
        self.assertTrue(storage.exists(image.image.name))
        self.assertTrue(image.image.url.startswith(settings.MEDIA_URL))

        with storage.open(image.image.name, "rb") as stored:
            self.assertEqual(stored.read(), image_bytes())

        # The card copy is a separate stored object, never a rename or reuse
        # of the original, so the detail page can keep serving the full photo.
        self.assertTrue(image.thumbnail)
        self.assertTrue(storage.exists(image.thumbnail.name))
        self.assertNotEqual(image.thumbnail.name, image.image.name)

    def test_detail_page_renders_storage_url(self):
        image = ListingImage.objects.create(
            listing=self.listing,
            image=uploaded_image("stored.png"),
        )

        response = self.client.get(
            reverse("listing_detail", args=[self.listing.public_id])
        )

        self.assertContains(response, image.image.url)


@override_settings(
    STORAGES={
        "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
        "staticfiles": {
            "BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"
        },
    }
)
class ListingFormTests(TestCase):
    def setUp(self):
        self.farmer = create_farmer()
        self.category = Category.objects.create(name="Test Produce")
        self.media_root = tempfile.mkdtemp()
        self.media_override = override_settings(MEDIA_ROOT=self.media_root)
        self.media_override.enable()
        self.addCleanup(self.media_override.disable)
        self.addCleanup(shutil.rmtree, self.media_root, ignore_errors=True)

    def valid_data(self, **overrides):
        data = {
            "title": "Fresh tomatoes",
            "category": self.category.pk,
            "condition": Listing.Condition.FRESH,
            "description": "Picked this morning.",
            "price": "120.00",
            "unit": Listing.Unit.KILOGRAM,
            "stock_quantity": "25",
            "status": Listing.Status.ACTIVE,
            "available_on": "2026-12-01",
            "meetup_location": "Quezon City",
        }
        data.update(overrides)
        return data

    def test_create_requires_at_least_one_photo(self):
        form = ListingForm(data=self.valid_data())

        self.assertFalse(form.is_valid())
        self.assertIn("images", form.errors)

    def test_create_accepts_one_photo(self):
        form = ListingForm(
            data=self.valid_data(),
            files={"images": [uploaded_image()]},
        )

        self.assertTrue(form.is_valid(), form.errors)

    def test_the_ready_date_opens_a_branded_calendar(self):
        self.client.force_login(self.farmer)

        response = self.client.get(reverse("listing_create"))
        html = response.content.decode()

        # The date input still holds the submitted value and is the whole
        # field without JavaScript; the button and calendar are drawn over it.
        self.assertRegex(
            html,
            r'<input[^>]*(?:type="date"[^>]*name="available_on"'
            r'|name="available_on"[^>]*type="date")',
        )
        self.assertContains(response, "data-date-picker")
        self.assertContains(response, 'id="available-on-trigger"')
        self.assertContains(response, 'aria-controls="available-on-panel"')
        self.assertContains(response, "js/date-picker.js")

    def test_create_requires_the_available_date(self):
        data = self.valid_data()
        data.pop("available_on")

        form = ListingForm(data=data, files={"images": [uploaded_image()]})

        self.assertFalse(form.is_valid())
        self.assertIn("available_on", form.errors)

    def test_create_stores_the_available_date(self):
        form = ListingForm(
            data=self.valid_data(available_on="2026-12-10"),
            files={"images": [uploaded_image()]},
        )

        self.assertTrue(form.is_valid(), form.errors)
        form.instance.farmer = self.farmer
        listing = form.save()

        self.assertEqual(listing.available_on.isoformat(), "2026-12-10")

    def test_create_rejects_a_malformed_available_date(self):
        form = ListingForm(
            data=self.valid_data(available_on="next week"),
            files={"images": [uploaded_image()]},
        )

        self.assertFalse(form.is_valid())
        self.assertIn("available_on", form.errors)

    def test_upload_strips_exif_gps_and_applies_orientation(self):
        upload = SimpleUploadedFile(
            "farm.jpg",
            gps_jpeg_bytes(),
            content_type="image/jpeg",
        )
        form = ListingForm(
            data=self.valid_data(),
            files={"images": [upload]},
        )
        self.assertTrue(form.is_valid(), form.errors)
        form.instance.farmer = self.farmer

        listing = form.save()
        stored = listing.images.get()

        with stored.image.open("rb") as file:
            with Image.open(file) as saved:
                self.assertEqual(saved.size, (10, 20))
                self.assertEqual(dict(saved.getexif()), {})
                self.assertEqual(dict(saved.getexif().get_ifd(0x8825)), {})

    def test_upload_rejects_unsupported_image_formats(self):
        buffer = io.BytesIO()
        Image.new("RGB", (20, 20), "green").save(buffer, format="BMP")
        upload = SimpleUploadedFile(
            "farm.bmp",
            buffer.getvalue(),
            content_type="image/bmp",
        )

        form = ListingForm(
            data=self.valid_data(),
            files={"images": [upload]},
        )

        self.assertFalse(form.is_valid())
        self.assertIn("JPEG, PNG, or WebP", form.errors["images"][0])
        self.assertNotIn(
            "Add at least one photo.",
            form.errors["images"],
            "A rejected upload must not also trigger the missing-photo error.",
        )

    def test_upload_extension_matches_detected_format(self):
        upload = SimpleUploadedFile(
            "farm.png",
            gps_jpeg_bytes(),
            content_type="image/png",
        )
        form = ListingForm(
            data=self.valid_data(),
            files={"images": [upload]},
        )
        self.assertTrue(form.is_valid(), form.errors)
        form.instance.farmer = self.farmer

        listing = form.save()

        self.assertTrue(listing.images.get().image.name.endswith(".jpg"))

    def test_upload_rejects_images_over_pixel_limit(self):
        with mock.patch.object(Image, "MAX_IMAGE_PIXELS", 300):
            form = ListingForm(
                data=self.valid_data(),
                files={"images": [uploaded_image()]},
            )
            with warnings.catch_warnings():
                warnings.simplefilter("ignore", Image.DecompressionBombWarning)
                self.assertFalse(form.is_valid())

        self.assertIn("too large", form.errors["images"][0])

    def test_create_rejects_more_than_five_photos(self):
        form = ListingForm(
            data=self.valid_data(),
            files={
                "images": [
                    uploaded_image(f"photo-{index}.png") for index in range(6)
                ]
            },
        )

        self.assertFalse(form.is_valid())
        self.assertIn("images", form.errors)

    def test_too_many_photos_rejected_before_image_validation(self):
        files = [
            SimpleUploadedFile(
                f"broken-{index}.png",
                b"not an image",
                content_type="image/png",
            )
            for index in range(6)
        ]

        form = ListingForm(
            data=self.valid_data(),
            files={"images": files},
        )

        self.assertFalse(form.is_valid())
        self.assertIn("Add at most 5 photos.", form.errors["images"][0])

    def test_oversized_photo_rejected_before_image_validation(self):
        upload = SimpleUploadedFile(
            "huge.png",
            b"x" * (5 * 1024 * 1024 + 1),
            content_type="image/png",
        )

        form = ListingForm(
            data=self.valid_data(),
            files={"images": [upload]},
        )

        self.assertFalse(form.is_valid())
        self.assertIn("smaller than 5 MB", form.errors["images"][0])

    def test_free_listing_needs_no_price(self):
        form = ListingForm(
            data=self.valid_data(is_free="on", price=""),
            files={"images": [uploaded_image()]},
        )

        self.assertTrue(form.is_valid(), form.errors)

    def test_free_listing_rejects_price(self):
        form = ListingForm(
            data=self.valid_data(is_free="on"),
            files={"images": [uploaded_image()]},
        )

        self.assertFalse(form.is_valid())
        self.assertIn("price", form.errors)

    def test_location_is_required(self):
        form = ListingForm(
            data=self.valid_data(meetup_location=""),
            files={"images": [uploaded_image()]},
        )

        self.assertFalse(form.is_valid())
        self.assertIn("meetup_location", form.errors)
        self.assertIn(
            "Add the listing location.",
            form.errors["meetup_location"],
        )

    def test_meetup_is_no_longer_a_form_field(self):
        form = ListingForm()

        self.assertNotIn("meetup", form.fields)
        self.assertTrue(form.fields["meetup_location"].required)
        self.assertEqual(form.fields["meetup_location"].label, "Location")

    def test_expired_cannot_be_chosen_by_hand(self):
        form = ListingForm()

        statuses = [value for value, label in form.fields["status"].choices]

        self.assertNotIn(Listing.Status.EXPIRED, statuses)
        self.assertIn(Listing.Status.ARCHIVED, statuses)

    def test_an_expired_listing_opens_as_active(self):
        listing = Listing.objects.create(
            available_on="2026-12-01",
            farmer=self.farmer,
            category=self.category,
            title="Expired squash",
            description="Sat idle.",
            price=Decimal("90.00"),
            stock_quantity=Decimal("3"),
            meetup_location="Quezon City",
        )
        Listing.objects.filter(pk=listing.pk).update(
            status=Listing.Status.EXPIRED
        )
        listing.refresh_from_db()

        form = ListingForm(instance=listing)

        self.assertEqual(form["status"].value(), Listing.Status.ACTIVE)

    def test_sold_out_listing_accepts_blank_restock_note(self):
        form = ListingForm(
            data=self.valid_data(
                status=Listing.Status.SOLD_OUT,
                status_note="",
            ),
            files={"images": [uploaded_image()]},
        )

        self.assertTrue(form.is_valid(), form.errors)

    def test_active_listing_rejects_zero_stock(self):
        form = ListingForm(
            data=self.valid_data(stock_quantity="0"),
            files={"images": [uploaded_image()]},
        )

        self.assertFalse(form.is_valid())
        self.assertIn(
            "Active listings need available stock",
            form.errors["stock_quantity"][0],
        )

    def test_saving_a_sold_out_listing_clears_stock(self):
        form = ListingForm(
            data=self.valid_data(
                status=Listing.Status.SOLD_OUT,
                stock_quantity="25",
            ),
            files={"images": [uploaded_image()]},
        )
        self.assertTrue(form.is_valid(), form.errors)
        form.instance.farmer = self.farmer

        listing = form.save()

        self.assertEqual(listing.stock_quantity, Decimal("0"))

    def test_edit_accepts_existing_photo_without_new_upload(self):
        listing = Listing.objects.create(
            available_on="2026-12-01",
            farmer=self.farmer,
            category=self.category,
            title="Existing",
            description="Already has a photo.",
            price=Decimal("50.00"),
        )
        ListingImage.objects.create(listing=listing, image=uploaded_image())

        form = ListingForm(
            data=self.valid_data(title="Existing"),
            instance=listing,
        )

        self.assertTrue(form.is_valid(), form.errors)

    def test_edit_rejects_removing_the_last_photo(self):
        listing = Listing.objects.create(
            available_on="2026-12-01",
            farmer=self.farmer,
            category=self.category,
            title="Existing",
            description="Already has a photo.",
            price=Decimal("50.00"),
        )
        image = ListingImage.objects.create(
            listing=listing,
            image=uploaded_image(),
        )

        form = ListingForm(
            data=self.valid_data(
                title="Existing",
                remove_images=[image.pk],
            ),
            instance=listing,
        )

        self.assertFalse(form.is_valid())
        self.assertIn("images", form.errors)

    def test_edit_counts_existing_and_new_photos_together(self):
        listing = Listing.objects.create(
            available_on="2026-12-01",
            farmer=self.farmer,
            category=self.category,
            title="Existing",
            description="Already has a photo.",
            price=Decimal("50.00"),
        )
        ListingImage.objects.create(listing=listing, image=uploaded_image())

        form = ListingForm(
            data=self.valid_data(title="Existing"),
            files={
                "images": [
                    uploaded_image(f"new-{index}.png") for index in range(5)
                ]
            },
            instance=listing,
        )

        self.assertFalse(form.is_valid())
        self.assertIn("images", form.errors)

    def test_failed_photo_upload_rolls_back_new_listing(self):
        written_files = []
        real_save = ListingImage.save

        def fail_after_first_upload(instance, *args, **kwargs):
            if written_files:
                raise RuntimeError("storage failed")
            result = real_save(instance, *args, **kwargs)
            written_files.append(instance.image.name)
            return result

        form = ListingForm(
            data=self.valid_data(),
            files={
                "images": [
                    uploaded_image("first.png"),
                    uploaded_image("second.png"),
                ]
            },
        )
        self.assertTrue(form.is_valid(), form.errors)
        form.instance.farmer = self.farmer

        with mock.patch.object(
            ListingImage,
            "save",
            autospec=True,
            side_effect=fail_after_first_upload,
        ):
            with self.assertRaises(RuntimeError):
                form.save()

        self.assertFalse(Listing.objects.filter(title="Fresh tomatoes").exists())
        self.assertEqual(ListingImage.objects.count(), 0)
        self.assertEqual(len(written_files), 1)
        self.assertFalse(storages["default"].exists(written_files[0]))

    def test_failed_upload_restores_removed_photo_and_listing(self):
        listing = Listing.objects.create(
            available_on="2026-12-01",
            farmer=self.farmer,
            category=self.category,
            title="Existing",
            description="Already has a photo.",
            price=Decimal("50.00"),
        )
        existing = ListingImage.objects.create(
            listing=listing,
            image=uploaded_image("existing.png"),
        )
        existing_name = existing.image.name

        form = ListingForm(
            data=self.valid_data(
                title="Renamed",
                remove_images=[existing.pk],
            ),
            files={"images": [uploaded_image("replacement.png")]},
            instance=listing,
        )
        self.assertTrue(form.is_valid(), form.errors)

        with mock.patch.object(
            ListingImage,
            "save",
            autospec=True,
            side_effect=RuntimeError("storage failed"),
        ):
            with self.assertRaises(RuntimeError):
                form.save()

        listing.refresh_from_db()
        self.assertEqual(listing.title, "Existing")
        self.assertTrue(ListingImage.objects.filter(pk=existing.pk).exists())
        self.assertTrue(storages["default"].exists(existing_name))


@override_settings(
    STORAGES={
        "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
        "staticfiles": {
            "BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"
        },
    }
)
class ListingViewTests(TestCase):
    def setUp(self):
        self.farmer = create_farmer()
        self.other_farmer = create_farmer("other-farmer")
        self.buyer = User.objects.create_user(
            "listing-buyer",
            email="listing-buyer@example.com",
            password="temporary-pass-1",
        )
        self.category = Category.objects.create(name="View Produce")
        self.media_root = tempfile.mkdtemp()
        self.media_override = override_settings(MEDIA_ROOT=self.media_root)
        self.media_override.enable()
        self.addCleanup(self.media_override.disable)
        self.addCleanup(shutil.rmtree, self.media_root, ignore_errors=True)

        self.listing = Listing.objects.create(
            available_on="2026-12-01",
            farmer=self.farmer,
            category=self.category,
            title="Existing tomatoes",
            description="Already listed.",
            price=Decimal("100.00"),
        )
        self.add_image(self.listing)

    def add_image(self, listing, filename="existing.png"):
        return ListingImage.objects.create(
            listing=listing,
            image=uploaded_image(filename),
            position=listing.images.count(),
        )

    def create_listings(self, count, status=Listing.Status.ACTIVE):
        Listing.objects.bulk_create(
            Listing(
                farmer=self.farmer,
                category=self.category,
                title=f"Bulk listing {index}",
                description="Bulk listing.",
                price=Decimal("10.00"),
                available_on="2026-12-01",
                status=status,
            )
            for index in range(count)
        )
        ListingCreationEvent.objects.bulk_create(
            ListingCreationEvent(farmer=self.farmer)
            for _ in range(count)
        )

    def valid_data(self, **overrides):
        data = {
            "title": "Fresh tomatoes",
            "category": self.category.pk,
            "condition": Listing.Condition.FRESH,
            "description": "Picked this morning.",
            "price": "120.00",
            "unit": Listing.Unit.KILOGRAM,
            "stock_quantity": "25",
            "status": Listing.Status.ACTIVE,
            "available_on": "2026-12-01",
            "meetup_location": "Quezon City",
        }
        data.update(overrides)
        return data

    def test_the_price_mode_is_two_exclusive_choices(self):
        self.client.force_login(self.farmer)

        response = self.client.get(reverse("listing_create"))
        html = response.content.decode()

        # For Sale and For Free are alternatives, not two labels that both
        # toggle one checkbox (clicking For Sale used to switch to For Free).
        self.assertEqual(html.count('type="radio" name="is_free"'), 2)
        self.assertIn('value="False"', html)
        self.assertIn('value="True"', html)
        self.assertNotIn('type="checkbox" name="is_free"', html)

    def test_the_category_field_can_be_searched(self):
        self.client.force_login(self.farmer)

        response = self.client.get(reverse("listing_create"))

        # The field's own button opens a panel holding the search box; the
        # select still holds the value that submits, so the POST contract is
        # unchanged and the panel is an enhancement over it.
        self.assertContains(response, "data-category-picker")
        self.assertContains(response, 'id="category-trigger"')
        self.assertContains(response, 'aria-controls="category-panel"')
        self.assertContains(response, 'id="category-search"')
        self.assertContains(response, "js/category-picker.js")

    def test_choosing_for_sale_keeps_the_listing_paid(self):
        form = ListingForm(
            data=self.valid_data(is_free="False"),
            files={"images": [uploaded_image()]},
        )

        self.assertTrue(form.is_valid(), form.errors)
        self.assertFalse(form.cleaned_data["is_free"])

    def test_the_form_prints_no_template_comment_markers(self):
        self.client.force_login(self.farmer)

        response = self.client.get(reverse("listing_create"))
        html = response.content.decode()

        # `{# ... #}` is a single-line comment; a wrapped one is body text.
        self.assertNotIn("{#", html)

    def test_the_reference_hook_does_not_print_its_comment(self):
        self.client.force_login(self.farmer)

        response = self.client.get(reverse("listing_create"))

        self.assertNotContains(
            response, "What the same category and unit sold for"
        )
        self.assertNotContains(response, "Two exclusive choices")

    def test_create_requires_login(self):
        response = self.client.get(reverse("listing_create"))

        self.assertRedirects(
            response,
            f"{reverse('account_login')}?next={reverse('listing_create')}",
        )

    def test_buyer_cannot_create_listing(self):
        self.client.force_login(self.buyer)

        response = self.client.get(reverse("listing_create"))

        self.assertEqual(response.status_code, 403)

    def test_farmer_can_create_listing_with_photo(self):
        self.client.force_login(self.farmer)

        response = self.client.post(
            reverse("listing_create"),
            {
                **self.valid_data(),
                "images": uploaded_image("cover.png"),
            },
        )

        self.assertRedirects(response, reverse("my_listings"))
        listing = Listing.objects.get(title="Fresh tomatoes")
        self.assertEqual(listing.farmer, self.farmer)
        self.assertEqual(listing.images.count(), 1)

    def test_expired_listings_do_not_count_against_the_open_limit(self):
        self.create_listings(Listing.MAX_OPEN_LISTINGS - 1)
        Listing.objects.filter(farmer=self.farmer).update(
            status=Listing.Status.EXPIRED
        )
        ListingCreationEvent.objects.filter(farmer=self.farmer).update(
            created_at=timezone.now() - timedelta(days=2)
        )
        self.client.force_login(self.farmer)

        response = self.client.get(reverse("listing_create"))

        self.assertEqual(response.status_code, 200)

    def test_create_page_redirects_when_open_listing_limit_is_reached(self):
        self.create_listings(Listing.MAX_OPEN_LISTINGS - 1)
        Listing.objects.filter(farmer=self.farmer).update(
            created_at=timezone.now() - timedelta(days=2)
        )
        ListingCreationEvent.objects.filter(farmer=self.farmer).update(
            created_at=timezone.now() - timedelta(days=2)
        )
        self.client.force_login(self.farmer)

        response = self.client.get(reverse("listing_create"), follow=True)

        self.assertEqual(
            response.redirect_chain,
            [(reverse("my_listings"), 302)],
        )
        self.assertContains(response, "Archive or delete one")

    def test_create_is_blocked_when_open_listing_limit_is_reached(self):
        self.create_listings(Listing.MAX_OPEN_LISTINGS - 1)
        Listing.objects.filter(farmer=self.farmer).update(
            created_at=timezone.now() - timedelta(days=2)
        )
        ListingCreationEvent.objects.filter(farmer=self.farmer).update(
            created_at=timezone.now() - timedelta(days=2)
        )
        self.client.force_login(self.farmer)

        response = self.client.post(
            reverse("listing_create"),
            {
                **self.valid_data(),
                "images": uploaded_image("cover.png"),
            },
            follow=True,
        )

        self.assertEqual(
            response.redirect_chain,
            [(reverse("my_listings"), 302)],
        )
        self.assertContains(response, "Archive or delete one")
        self.assertFalse(Listing.objects.filter(title="Fresh tomatoes").exists())

    def test_create_is_blocked_after_daily_limit(self):
        self.create_listings(
            Listing.MAX_LISTINGS_PER_DAY - 1,
            status=Listing.Status.ARCHIVED,
        )
        self.client.force_login(self.farmer)

        response = self.client.post(
            reverse("listing_create"),
            {
                **self.valid_data(),
                "images": uploaded_image("cover.png"),
            },
            follow=True,
        )

        self.assertEqual(
            response.redirect_chain,
            [(reverse("my_listings"), 302)],
        )
        self.assertContains(response, "in 24 hours")
        self.assertFalse(Listing.objects.filter(title="Fresh tomatoes").exists())

    def test_deleting_listing_does_not_reset_daily_limit(self):
        self.create_listings(Listing.MAX_LISTINGS_PER_DAY - 1)
        self.listing.delete()
        self.client.force_login(self.farmer)

        response = self.client.post(
            reverse("listing_create"),
            {
                **self.valid_data(),
                "images": uploaded_image("cover.png"),
            },
            follow=True,
        )

        self.assertEqual(
            response.redirect_chain,
            [(reverse("my_listings"), 302)],
        )
        self.assertContains(response, "in 24 hours")
        self.assertFalse(Listing.objects.filter(title="Fresh tomatoes").exists())

    def test_search_does_not_match_farmer_real_name(self):
        self.farmer.first_name = "Juan"
        self.farmer.last_name = "DelaCruz"
        self.farmer.save(update_fields=["first_name", "last_name"])

        by_first = self.client.get(reverse("listings"), {"q": "Juan"})
        by_last = self.client.get(reverse("listings"), {"q": "DelaCruz"})
        by_username = self.client.get(
            reverse("listings"), {"q": self.farmer.username}
        )

        self.assertNotContains(by_first, self.listing.title)
        self.assertNotContains(by_last, self.listing.title)
        # The internal handle is never a public search key.
        self.assertNotContains(by_username, self.listing.title)

    def test_listing_clean_collects_multiple_errors(self):
        listing = Listing(
            farmer=self.farmer,
            category=self.category,
            title="Bad listing",
            description="Invalid fields",
            price=None,
            is_free=False,
            meetup_location="",
            status=Listing.Status.ACTIVE,
            stock_quantity=Decimal("0"),
        )
        with self.assertRaises(ValidationError) as exc:
            listing.clean()

        self.assertIn("price", exc.exception.error_dict)
        self.assertIn("meetup_location", exc.exception.error_dict)
        self.assertIn("stock_quantity", exc.exception.error_dict)

    def test_create_rejects_listing_without_location(self):
        self.client.force_login(self.farmer)

        response = self.client.post(
            reverse("listing_create"),
            {
                **self.valid_data(meetup_location=""),
                "images": uploaded_image("cover.png"),
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Add the listing location.")
        self.assertFalse(Listing.objects.filter(title="Fresh tomatoes").exists())

    def test_create_page_collects_location_without_a_meetup_toggle(self):
        self.client.force_login(self.farmer)

        response = self.client.get(reverse("listing_create"))

        self.assertContains(response, "Notes for the buyer")
        self.assertContains(response, 'name="meetup_location"')
        self.assertNotContains(response, 'name="meetup"')
        self.assertNotContains(response, "Meet-up")

    def test_create_rejects_listing_without_photo(self):
        self.client.force_login(self.farmer)

        response = self.client.post(
            reverse("listing_create"),
            self.valid_data(),
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Add at least one photo.")
        self.assertFalse(Listing.objects.filter(title="Fresh tomatoes").exists())

    def test_invalid_create_marks_the_field_and_summarises_the_errors(self):
        """A validation error is visible at the top and on the field itself."""

        self.client.force_login(self.farmer)

        response = self.client.post(reverse("listing_create"), self.valid_data())

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Please fix the highlighted fields.")
        self.assertContains(response, 'href="#id_images"')
        self.assertContains(response, '<div class="field-error">')

    def test_limit_error_appears_as_an_error_notification(self):
        """A queued error lands on the redirect target, styled as an error."""

        self.create_listings(Listing.MAX_OPEN_LISTINGS - 1)
        Listing.objects.filter(farmer=self.farmer).update(
            created_at=timezone.now() - timedelta(days=2)
        )
        ListingCreationEvent.objects.filter(farmer=self.farmer).update(
            created_at=timezone.now() - timedelta(days=2)
        )
        self.client.force_login(self.farmer)

        response = self.client.get(reverse("listing_create"), follow=True)

        stacks, items = flash_stack_state(response.content.decode())
        self.assertEqual(stacks, 1)
        self.assertEqual(
            items,
            [{"level": "error", "role": "alert", "inside_stack": True}],
        )
        self.assertContains(response, 'class="flash flash--error"')
        self.assertContains(response, "Archive or delete one")
        self.assertContains(response, "data-flash-dismiss")
        self.assertContains(response, 'aria-label="Dismiss"')

    def test_create_success_is_announced_in_the_same_stack(self):
        """A saved change reports success in the one notification stack."""

        self.client.force_login(self.farmer)

        response = self.client.post(
            reverse("listing_create"),
            {
                **self.valid_data(),
                "images": uploaded_image("cover.png"),
            },
            follow=True,
        )

        stacks, items = flash_stack_state(response.content.decode())
        self.assertEqual(stacks, 1)
        self.assertEqual(
            items,
            [{"level": "success", "role": "status", "inside_stack": True}],
        )
        self.assertContains(response, 'class="flash flash--success"')
        self.assertContains(response, "Your listing has been created.")

    def test_owner_can_update_listing(self):
        self.client.force_login(self.farmer)

        response = self.client.post(
            reverse("listing_update", args=[self.listing.public_id]),
            self.valid_data(title="Updated tomatoes"),
        )

        self.assertRedirects(response, reverse("my_listings"))
        self.listing.refresh_from_db()
        self.assertEqual(self.listing.title, "Updated tomatoes")
        self.assertEqual(self.listing.images.count(), 1)

    def test_invalid_edit_heading_keeps_the_saved_title(self):
        self.client.force_login(self.farmer)

        with tempfile.TemporaryDirectory() as template_root:
            template_dir = Path(template_root) / "listings"
            template_dir.mkdir()
            (template_dir / "listing_form.html").write_text(
                "HEADING:{{ listing.title }} BODY:{{ form.title.value }}",
                encoding="utf-8",
            )
            templates = [
                {
                    "BACKEND": (
                        "django.template.backends.django.DjangoTemplates"
                    ),
                    "DIRS": [template_root],
                    "APP_DIRS": False,
                    "OPTIONS": {},
                }
            ]

            with override_settings(TEMPLATES=templates):
                response = self.client.post(
                    reverse(
                        "listing_update",
                        args=[self.listing.public_id],
                    ),
                    self.valid_data(title="Unsaved title", price=""),
                )

        self.assertContains(response, "HEADING:Existing tomatoes")
        self.assertNotContains(response, "HEADING:Unsaved title")
        self.assertContains(response, "BODY:Unsaved title")

    def test_non_owner_cannot_update_listing(self):
        self.client.force_login(self.other_farmer)

        response = self.client.get(
            reverse("listing_update", args=[self.listing.public_id])
        )

        self.assertEqual(response.status_code, 404)

    def test_buyer_cannot_update_listing(self):
        self.client.force_login(self.buyer)

        response = self.client.get(
            reverse("listing_update", args=[self.listing.public_id])
        )

        self.assertEqual(response.status_code, 404)

    def test_owner_can_delete_listing(self):
        self.client.force_login(self.farmer)

        response = self.client.get(
            reverse("listing_delete", args=[self.listing.public_id])
        )

        self.assertEqual(response.status_code, 200)

        response = self.client.post(
            reverse("listing_delete", args=[self.listing.public_id])
        )

        self.assertRedirects(response, reverse("my_listings"))
        self.assertFalse(Listing.objects.filter(pk=self.listing.pk).exists())

    def test_non_owner_cannot_delete_listing(self):
        self.client.force_login(self.other_farmer)

        response = self.client.post(
            reverse("listing_delete", args=[self.listing.public_id])
        )

        self.assertEqual(response.status_code, 404)

    def test_my_listings_only_shows_own(self):
        other_listing = Listing.objects.create(
            available_on="2026-12-01",
            farmer=self.other_farmer,
            category=self.category,
            title="Someone else's tomatoes",
            description="Not mine.",
            price=Decimal("90.00"),
        )
        self.client.force_login(self.farmer)

        response = self.client.get(reverse("my_listings"))

        self.assertContains(response, self.listing.title)
        self.assertNotContains(response, other_listing.title)

    def test_my_listings_pluralizes_a_single_save(self):
        ListingLike.objects.create(user=self.buyer, listing=self.listing)
        self.client.force_login(self.farmer)

        response = self.client.get(reverse("my_listings"))

        html = response.content.decode()
        self.assertNotIn("1 saves", html)
        self.assertRegex(html, r"\b1 save\b")

    def test_my_listings_does_not_render_template_comments(self):
        self.client.force_login(self.farmer)

        response = self.client.get(reverse("my_listings"))

        self.assertNotContains(response, "{#")

    def test_my_listings_shows_restock_note(self):
        self.listing.status = Listing.Status.SOLD_OUT
        self.listing.status_note = "Back in stock Friday."
        self.listing.save()
        self.client.force_login(self.farmer)

        response = self.client.get(reverse("my_listings"))

        self.assertContains(response, "Sold out")
        self.assertContains(response, "Back in stock Friday.")

    def test_my_listings_paginates(self):
        self.create_listings(LISTINGS_PER_PAGE)
        self.client.force_login(self.farmer)

        first_page = self.client.get(reverse("my_listings"))
        second_page = self.client.get(reverse("my_listings"), {"page": 2})

        self.assertEqual(
            first_page.context["page_obj"].paginator.count,
            LISTINGS_PER_PAGE + 1,
        )
        self.assertEqual(
            len(first_page.context["listings"]),
            LISTINGS_PER_PAGE,
        )
        self.assertEqual(len(second_page.context["listings"]), 1)
        self.assertContains(first_page, "Page 1 of 2")
        self.assertContains(second_page, "Page 2 of 2")

    def test_my_listings_query_count_is_constant(self):
        self.client.force_login(self.farmer)

        with CaptureQueriesContext(connection) as one_listing:
            self.client.get(reverse("my_listings"))

        self.create_listings(5)

        with CaptureQueriesContext(connection) as many_listings:
            self.client.get(reverse("my_listings"))

        self.assertEqual(
            len(many_listings.captured_queries),
            len(one_listing.captured_queries),
        )

    def test_buyer_cannot_open_my_listings(self):
        self.client.force_login(self.buyer)

        response = self.client.get(reverse("my_listings"))

        self.assertEqual(response.status_code, 403)

    def test_owner_can_remove_one_photo(self):
        second = self.add_image(self.listing, "second.png")
        self.client.force_login(self.farmer)

        response = self.client.post(
            reverse("listing_update", args=[self.listing.public_id]),
            {
                **self.valid_data(title=self.listing.title),
                "remove_images": [second.pk],
            },
        )

        self.assertRedirects(response, reverse("my_listings"))
        self.assertEqual(self.listing.images.count(), 1)

    def test_owner_can_add_a_photo(self):
        self.client.force_login(self.farmer)

        response = self.client.post(
            reverse("listing_update", args=[self.listing.public_id]),
            {
                **self.valid_data(title=self.listing.title),
                "images": uploaded_image("added.png"),
            },
        )

        self.assertRedirects(response, reverse("my_listings"))
        self.assertEqual(self.listing.images.count(), 2)


@override_settings(
    STORAGES={
        "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
        "staticfiles": {
            "BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"
        },
    }
)


class ListingStatusActionTests(TestCase):
    """The dashboard's one-tap sold-out / available switch."""

    def setUp(self):
        self.farmer = create_farmer("status-farmer")
        self.other_farmer = create_farmer("status-other")
        self.category = Category.objects.create(name="Status Produce")
        self.listing = Listing.objects.create(
            available_on="2026-12-01",
            farmer=self.farmer,
            category=self.category,
            title="Status tomatoes",
            description="Fresh from the farm.",
            price=Decimal("50.00"),
            stock_quantity=Decimal("4"),
        )
        self.url = reverse("listing_status", args=[self.listing.public_id])

    def reload(self):
        self.listing.refresh_from_db()
        return self.listing

    def test_the_owner_marks_a_listing_sold_out(self):
        self.client.force_login(self.farmer)

        response = self.client.post(self.url)

        self.assertRedirects(response, reverse("my_listings"))
        listing = self.reload()
        self.assertEqual(listing.status, Listing.Status.SOLD_OUT)
        self.assertEqual(listing.stock_quantity, Decimal("0"))
        self.assertIsNotNone(listing.sold_out_at)

    def test_the_owner_puts_a_sold_out_listing_back(self):
        Listing.objects.filter(pk=self.listing.pk).update(
            status=Listing.Status.SOLD_OUT,
            stock_quantity=Decimal("0"),
            status_note="Back on Friday.",
            sold_out_at=timezone.now(),
        )
        self.client.force_login(self.farmer)

        response = self.client.post(self.url, {"stock_quantity": "3"})

        self.assertRedirects(response, reverse("my_listings"))
        listing = self.reload()
        self.assertEqual(listing.status, Listing.Status.ACTIVE)
        # The amount the farmer typed is what goes back on the market.
        self.assertEqual(listing.stock_quantity, Decimal("3.00"))
        self.assertIsNone(listing.sold_out_at)
        self.assertEqual(listing.status_note, "")

    def test_reopening_without_an_amount_is_refused(self):
        Listing.objects.filter(pk=self.listing.pk).mark_sold_out()
        self.client.force_login(self.farmer)

        response = self.client.post(self.url, follow=True)

        listing = self.reload()
        self.assertEqual(listing.status, Listing.Status.SOLD_OUT)
        self.assertEqual(listing.stock_quantity, Decimal("0"))
        self.assertContains(
            response, "Enter the amount you have in stock"
        )

    def test_reopening_with_junk_is_refused(self):
        Listing.objects.filter(pk=self.listing.pk).mark_sold_out()
        self.client.force_login(self.farmer)

        for value in ("0", "-2", "a lot"):
            self.client.post(self.url, {"stock_quantity": value}, follow=True)
            self.assertEqual(self.reload().status, Listing.Status.SOLD_OUT)

    def test_another_farmer_gets_a_404(self):
        self.client.force_login(self.other_farmer)

        response = self.client.post(self.url)

        self.assertEqual(response.status_code, 404)
        self.assertEqual(self.reload().status, Listing.Status.ACTIVE)

    def test_a_draft_is_left_alone(self):
        Listing.objects.filter(pk=self.listing.pk).update(
            status=Listing.Status.DRAFT
        )
        self.client.force_login(self.farmer)

        response = self.client.post(self.url, follow=True)

        self.assertEqual(self.reload().status, Listing.Status.DRAFT)
        self.assertContains(response, "Only a live listing")

    def test_the_owner_restores_an_expired_listing(self):
        Listing.objects.filter(pk=self.listing.pk).update(
            status=Listing.Status.EXPIRED,
            status_note="",
        )
        self.client.force_login(self.farmer)

        response = self.client.post(self.url, {"stock_quantity": "4"})

        self.assertRedirects(response, reverse("my_listings"))
        listing = self.reload()
        self.assertEqual(listing.status, Listing.Status.ACTIVE)
        self.assertEqual(listing.stock_quantity, Decimal("4.00"))
        self.assertEqual(listing.status_note, "")

    def test_an_expired_sold_out_listing_takes_the_typed_amount(self):
        Listing.objects.filter(pk=self.listing.pk).update(
            status=Listing.Status.EXPIRED,
            stock_quantity=Decimal("0"),
            sold_out_at=None,
        )
        self.client.force_login(self.farmer)

        self.client.post(self.url, {"stock_quantity": "2"})

        listing = self.reload()
        self.assertEqual(listing.status, Listing.Status.ACTIVE)
        self.assertEqual(listing.stock_quantity, Decimal("2.00"))

    def test_get_is_not_allowed(self):
        self.client.force_login(self.farmer)

        self.assertEqual(self.client.get(self.url).status_code, 405)

    def test_anonymous_visitors_are_sent_to_login(self):
        response = self.client.post(self.url)

        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse("account_login"), response.url)

    def test_the_dashboard_offers_the_right_button(self):
        self.client.force_login(self.farmer)

        self.assertContains(self.client.get(reverse("my_listings")), "Mark sold out")

        Listing.objects.filter(pk=self.listing.pk).mark_sold_out()
        dashboard = self.client.get(reverse("my_listings"))
        self.assertContains(dashboard, "Mark available")
        # Reopening asks for the amount instead of assuming one unit.
        self.assertContains(dashboard, 'name="stock_quantity"')


class ListingAgeFilterTests(TestCase):
    """`age_since` reports one unit, so a card badge stays short and readable."""

    def test_age_since_reports_a_single_unit(self):
        now = timezone.now()
        cases = [
            (None, ""),
            (timedelta(seconds=30), "just now"),
            (timedelta(seconds=59), "just now"),
            (timedelta(minutes=1), "1 minute ago"),
            (timedelta(minutes=59), "59 minutes ago"),
            (timedelta(hours=1), "1 hour ago"),
            (timedelta(hours=18, minutes=59), "18 hours ago"),
            (timedelta(hours=23, minutes=59), "23 hours ago"),
            (timedelta(days=1, hours=5), "1 day ago"),
            (timedelta(days=6, hours=23), "6 days ago"),
            (timedelta(days=10), "1 week ago"),
            (timedelta(days=29), "4 weeks ago"),
            (timedelta(days=60), "2 months ago"),
            (timedelta(days=400), "1 year ago"),
            (timedelta(days=800), "2 years ago"),
        ]

        for delta, expected in cases:
            with self.subTest(delta=delta):
                value = None if delta is None else now - delta
                self.assertEqual(age_since(value), expected)

    def test_card_shows_single_unit_age(self):
        listing = Listing.objects.create(
            available_on="2026-12-01",
            farmer=create_farmer("agefarmer"),
            category=Category.objects.create(name="Age Test Produce"),
            title="Aged squash",
            description="From last season.",
            price=Decimal("10.00"),
            unit=Listing.Unit.KILOGRAM,
            stock_quantity=Decimal("2"),
            status=Listing.Status.ACTIVE,
            meetup_location="Public market",
        )
        Listing.objects.filter(pk=listing.pk).update(
            created_at=timezone.now() - timedelta(days=1, hours=3)
        )

        response = self.client.get(reverse("listings"))

        self.assertContains(response, "1 day ago")
        self.assertNotContains(response, "1 day, 3 hours ago")

    def test_age_since_speaks_filipino(self):
        now = timezone.now()

        with translation.override("fil"):
            self.assertEqual(
                age_since(now - timedelta(seconds=30)), "ngayon lang"
            )
            self.assertEqual(
                age_since(now - timedelta(minutes=5)),
                "5 minuto ang nakalipas",
            )
            self.assertEqual(
                age_since(now - timedelta(days=3)), "3 araw ang nakalipas"
            )


class FilipinoCatalogTests(TestCase):
    """The committed .mo carries the plural forms the templates ask for.

    A compiled catalog that drops plurals falls back to English silently, so
    this reads the shipped file through Django's own loader.
    """

    def test_save_counts_translate(self):
        with translation.override("fil"):
            one = ngettext("%(count)s save", "%(count)s saves", 1) % {
                "count": 1
            }
            many = ngettext("%(count)s save", "%(count)s saves", 3) % {
                "count": 3
            }

        self.assertEqual(one, "1 nag-save")
        self.assertEqual(many, "3 nag-save")


class ListingBrowseTests(TestCase):
    def setUp(self):
        self.farmer = create_farmer("browse-farmer")
        self.farmer.profile.display_name = "Browse Farm"
        self.farmer.profile.save(update_fields=["display_name"])
        self.category = Category.objects.create(name="Browse Vegetables")
        self.other_category = Category.objects.create(name="Browse Fruit")
        self.media_root = tempfile.mkdtemp()
        self.media_override = override_settings(MEDIA_ROOT=self.media_root)
        self.media_override.enable()
        self.addCleanup(self.media_override.disable)
        self.addCleanup(shutil.rmtree, self.media_root, ignore_errors=True)

        self.active = self.make_listing(
            "Active tomatoes",
            description="Leafy greens from the farm.",
            meetup_location="Public market",
        )
        self.sold_out = self.make_listing(
            "Sold out mangoes",
            category=self.other_category,
            condition=Listing.Condition.RIPE,
            price=Decimal("80.00"),
            status=Listing.Status.SOLD_OUT,
        )
        self.free = self.make_listing(
            "Free lemons",
            description="A giveaway box.",
            price=None,
            is_free=True,
        )
        self.draft = self.make_listing(
            "Draft squash",
            status=Listing.Status.DRAFT,
        )
        self.archived = self.make_listing(
            "Archived corn",
            status=Listing.Status.ARCHIVED,
        )

    def make_listing(self, title, **overrides):
        data = {
            "farmer": self.farmer,
            "category": self.category,
            "title": title,
            "description": "Fresh from the farm.",
            "price": Decimal("100.00"),
            "stock_quantity": Decimal("10"),
            "available_on": "2026-12-01",
            "meetup_location": "Public market",
        }
        data.update(overrides)
        return Listing.objects.create(**data)

    def test_root_serves_the_landing_page(self):
        response = self.client.get("/")

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "listings/listings.html")
        self.assertContains(
            response,
            'href="{}"'.format(reverse("listings")),
        )

    def test_browse_shows_only_public_statuses(self):
        expired = self.make_listing(
            "Expired cabbage",
            status=Listing.Status.EXPIRED,
        )

        response = self.client.get(reverse("listings"))

        self.assertContains(response, self.active.title)
        self.assertContains(response, self.sold_out.title)
        self.assertContains(response, self.free.title)
        self.assertNotContains(response, self.draft.title)
        self.assertNotContains(response, self.archived.title)
        self.assertNotContains(response, expired.title)

    def test_a_script_payload_is_escaped_on_the_card_and_the_detail_page(self):
        payload = "<script>alert(1)</script>"
        listing = self.make_listing(
            f"{payload} tomatoes",
            description=payload,
        )

        for url in (
            reverse("listings"),
            reverse("listing_detail", args=[listing.public_id]),
        ):
            response = self.client.get(url)

            self.assertEqual(response.status_code, 200)
            # The stored markup is rendered as text, never as an element.
            self.assertNotContains(response, payload)
            self.assertContains(response, "&lt;script&gt;alert(1)&lt;/script&gt;")

    def test_browse_card_shows_saved_state_for_the_liker(self):
        buyer = create_farmer("browse-liker")
        ListingLike.objects.create(user=buyer, listing=self.active)
        self.client.force_login(buyer)

        response = self.client.get(reverse("listings"))

        self.assertContains(response, "♥ Saved")

    def test_browse_card_shows_save_link_for_anonymous_visitors(self):
        response = self.client.get(reverse("listings"))

        self.assertContains(response, "♡ Save")

    def test_browse_card_exposes_the_live_saves_hooks(self):
        buyer = create_farmer("browse-saves-hook")
        ListingLike.objects.create(user=buyer, listing=self.active)
        self.client.force_login(buyer)

        response = self.client.get(reverse("listings"))

        self.assertContains(
            response,
            f'data-listing-saves="{self.active.public_id}"',
        )
        self.assertContains(
            response,
            f'data-listing-id="{self.active.public_id}"',
        )
        self.assertContains(response, 'data-likes-total="1"')

    def test_browse_card_pluralizes_a_single_save(self):
        liker = create_farmer("browse-single-save")
        ListingLike.objects.create(user=liker, listing=self.active)
        # Signed in, so the card renders the like form that carries the label.
        self.client.force_login(liker)

        response = self.client.get(reverse("listings"))

        html = response.content.decode()
        self.assertNotIn("1 saves", html)
        self.assertRegex(html, r"\b1 save\b")
        # The script copies this label instead of rebuilding "N saves" itself.
        self.assertIn('data-likes-label="1 save"', html)

    def test_browse_card_keeps_the_plural_with_no_saves(self):
        response = self.client.get(reverse("listings"))

        self.assertContains(response, "0 saves")

    def test_browse_card_menu_offers_copy_and_a_save_link(self):
        response = self.client.get(reverse("listings"))

        html = response.content.decode()

        self.assertIn('aria-label="More options for ', html)
        self.assertNotIn("View listing", html)
        self.assertIn("Copy link", html)
        self.assertIn("Save listing", html)
        self.assertNotIn("Report listing", html)
        self.assertIn(
            'data-copy-link="{}"'.format(
                reverse("listing_detail", args=[self.active.public_id])
            ),
            html,
        )

    def test_card_menu_reports_a_listing_to_a_signed_in_non_owner(self):
        buyer = create_farmer("card-menu-reporter")
        self.client.force_login(buyer)

        response = self.client.get(reverse("listings"))

        self.assertContains(response, "Report listing")
        self.assertContains(
            response,
            "{}?listing={}".format(
                reverse("report_create"), self.active.public_id
            ),
        )
        self.assertContains(
            response,
            "block px-3 py-2 text-red-600 hover:bg-red-50",
        )

    def test_card_menu_save_carries_the_state_it_wants(self):
        buyer = create_farmer("card-menu-saver")
        ListingLike.objects.create(user=buyer, listing=self.active)
        self.client.force_login(buyer)

        response = self.client.get(reverse("listings"))

        self.assertContains(response, "Remove save")
        self.assertContains(response, 'name="liked" value="0"')
        self.assertContains(
            response,
            reverse("listing_like_toggle", args=[self.active.public_id]),
        )

    def test_owner_card_menu_omits_save_and_report(self):
        self.client.force_login(self.farmer)

        response = self.client.get(reverse("my_listings"))

        self.assertContains(response, "More options for")
        self.assertNotContains(response, "View listing")
        self.assertContains(response, "Copy link")
        self.assertNotContains(response, "Report listing")
        self.assertNotContains(response, "Save listing")

    def test_cards_never_carry_a_market_reference(self):
        """The reference price belongs to the form and its stated screens.

        Browse, the saved grid and the farmer dashboard show the asking price
        only; the listing detail keeps its panel (asserted in pricing tests).
        """

        response = self.client.get(reverse("listings"))
        self.assertNotContains(response, "Market reference")

        self.client.force_login(self.farmer)
        for name in ("my_listings", "liked_listings"):
            response = self.client.get(reverse(name))
            self.assertNotContains(response, "Market reference", msg_prefix=name)

    def test_search_matches_title_description_and_category(self):
        cases = (
            ("tomatoes", self.active.title),
            ("leafy", self.active.title),
            ("Browse Fruit", self.sold_out.title),
            ("Browse Farm", self.active.title),
            ("browse tomatoes", self.active.title),
        )

        for query, expected in cases:
            with self.subTest(query=query):
                response = self.client.get(reverse("listings"), {"q": query})
                self.assertContains(response, expected)

    def test_search_query_is_capped(self):
        response = self.client.get(reverse("listings"), {"q": "a" * 500})

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            len(response.context["query"]),
            SEARCH_QUERY_MAX_LENGTH,
        )

    def test_search_suggests_categories_by_prefix(self):
        response = self.client.get(
            reverse("listing_suggestions"), {"q": "mang"}
        )

        self.assertEqual(response.status_code, 200)
        labels = [item["label"] for item in response.json()["suggestions"]]
        self.assertIn("Mango", labels)
        self.assertIn("Mangosteen", labels)
        self.assertLess(labels.index("Mango"), labels.index("Mangosteen"))

    def test_search_suggestions_tolerate_a_typo(self):
        response = self.client.get(
            reverse("listing_suggestions"), {"q": "mangoosten"}
        )

        labels = [item["label"] for item in response.json()["suggestions"]]
        self.assertIn("Mangosteen", labels)

    def test_search_suggestions_are_capped_and_empty_without_a_query(self):
        capped = self.client.get(
            reverse("listing_suggestions"), {"q": "a" * 500}
        )
        empty = self.client.get(reverse("listing_suggestions"))

        self.assertEqual(capped.status_code, 200)
        self.assertLessEqual(len(capped.json()["suggestions"]), 8)
        self.assertEqual(empty.json()["suggestions"], [])

    def test_search_suggestions_do_not_repeat_a_title(self):
        self.make_listing("Duplicate squash")
        self.make_listing("Duplicate squash")

        response = self.client.get(
            reverse("listing_suggestions"), {"q": "duplicate squash"}
        )

        labels = [item["label"] for item in response.json()["suggestions"]]
        self.assertEqual(labels.count("Duplicate squash"), 1)

    def test_search_falls_back_to_close_spellings(self):
        response = self.client.get(reverse("listings"), {"q": "tomatos"})

        self.assertContains(response, self.active.title)
        self.assertTrue(response.context["fuzzy_applied"])

    def test_exact_search_skips_the_typo_fallback(self):
        response = self.client.get(reverse("listings"), {"q": "tomatoes"})

        self.assertContains(response, self.active.title)
        self.assertFalse(response.context["fuzzy_applied"])

    @override_settings(
        MARKETPLACE_RATE_LIMITS_ENABLED=True,
        SEARCH_RATE=(1, 60),
    )
    def test_suggest_is_throttled_per_client(self):
        from django.core.cache import cache

        cache.clear()
        url = reverse("listing_suggestions")

        first = self.client.get(url, {"q": "mangoosten"}, REMOTE_ADDR="10.0.0.1")
        second = self.client.get(url, {"q": "mangoosten"}, REMOTE_ADDR="10.0.0.1")
        other = self.client.get(url, {"q": "mangoosten"}, REMOTE_ADDR="10.0.0.2")

        self.assertEqual(first.status_code, 200)
        self.assertIn(
            "Mangosteen", [item["label"] for item in first.json()["suggestions"]]
        )
        self.assertEqual(second.status_code, 429)
        self.assertEqual(other.status_code, 200)
        self.assertIn(
            "Mangosteen", [item["label"] for item in other.json()["suggestions"]]
        )

    @override_settings(
        MARKETPLACE_RATE_LIMITS_ENABLED=True,
        SEARCH_RATE=(1, 60),
        TRUST_X_FORWARDED_PROTO=True,
    )
    def test_suggest_throttle_follows_the_address_behind_a_proxy(self):
        from django.core.cache import cache

        cache.clear()
        url = reverse("listing_suggestions")
        # Behind a proxy every request arrives from the proxy's address, so
        # REMOTE_ADDR alone would put every anonymous visitor in one bucket.
        socket = {"REMOTE_ADDR": "10.0.0.1"}

        first = self.client.get(
            url, {"q": "mangoosten"}, HTTP_X_FORWARDED_FOR="203.0.113.1", **socket
        )
        second = self.client.get(
            url, {"q": "mangoosten"}, HTTP_X_FORWARDED_FOR="203.0.113.1", **socket
        )
        other = self.client.get(
            url, {"q": "mangoosten"}, HTTP_X_FORWARDED_FOR="203.0.113.2", **socket
        )

        self.assertEqual(first.status_code, 200)
        self.assertEqual(second.status_code, 429)
        self.assertEqual(other.status_code, 200)

    @override_settings(
        MARKETPLACE_RATE_LIMITS_ENABLED=True,
        SEARCH_RATE=(1, 60),
    )
    def test_typo_fallback_is_throttled_without_breaking_browse(self):
        from django.core.cache import cache

        cache.clear()
        url = reverse("listings")

        first = self.client.get(url, {"q": "tomatos"}, REMOTE_ADDR="10.0.0.1")
        second = self.client.get(url, {"q": "tomatos"}, REMOTE_ADDR="10.0.0.1")
        other = self.client.get(url, {"q": "tomatos"}, REMOTE_ADDR="10.0.0.2")

        self.assertTrue(first.context["fuzzy_applied"])
        self.assertEqual(second.status_code, 200)
        self.assertFalse(second.context["fuzzy_applied"])
        self.assertTrue(other.context["fuzzy_applied"])

    def test_browse_links_matching_categories_as_banners(self):
        vegetables = Category.objects.get(slug="vegetables")

        response = self.client.get(reverse("listings"), {"q": "vegetables"})

        self.assertContains(response, "data-search-banner=\"Vegetables\"")
        self.assertContains(
            response,
            reverse(
                "category_detail",
                args=[vegetables.public_id, vegetables.slug],
            ),
        )

    def test_fragment_request_returns_only_the_results(self):
        response = self.client.get(
            reverse("listings"),
            {"q": "tomatoes"},
            headers={"X-Listings-Fragment": "1"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "listings/_results.html")
        self.assertTemplateNotUsed(response, "listings/listings.html")
        self.assertContains(response, self.active.title)
        self.assertNotContains(response, "<!doctype html>")

    def test_browse_filters_by_category(self):
        response = self.client.get(
            reverse("listings"),
            {"category": self.other_category.slug},
        )

        self.assertContains(response, self.sold_out.title)
        self.assertNotContains(response, self.active.title)

    def test_browse_filters_by_condition(self):
        response = self.client.get(
            reverse("listings"),
            {"condition": Listing.Condition.RIPE},
        )

        self.assertContains(response, self.sold_out.title)
        self.assertNotContains(response, self.active.title)

    def test_browse_filters_free_and_paid(self):
        free_response = self.client.get(
            reverse("listings"),
            {"pricing": "free"},
        )
        paid_response = self.client.get(
            reverse("listings"),
            {"pricing": "paid"},
        )

        self.assertContains(free_response, self.free.title)
        self.assertNotContains(free_response, self.active.title)
        self.assertContains(paid_response, self.active.title)
        self.assertNotContains(paid_response, self.free.title)

    def test_browse_filters_by_location(self):
        self.make_listing("Lucena eggplant", meetup_location="Lucena City")

        response = self.client.get(reverse("listings"), {"location": "lucena"})

        self.assertContains(response, "Lucena eggplant")
        self.assertNotContains(response, self.active.title)

    def test_browse_filters_by_price_range(self):
        response = self.client.get(
            reverse("listings"),
            {"min_price": "90", "max_price": "110"},
        )

        self.assertContains(response, self.active.title)
        self.assertNotContains(response, self.sold_out.title)  # ₱80.00
        self.assertNotContains(response, self.free.title)

    def test_a_price_range_leaves_out_free_listings(self):
        response = self.client.get(reverse("listings"), {"min_price": "1"})

        self.assertContains(response, self.sold_out.title)
        self.assertNotContains(response, self.free.title)

    def test_an_unusable_price_is_ignored(self):
        for raw in ("abc", "-5", ""):
            with self.subTest(raw=raw):
                response = self.client.get(
                    reverse("listings"), {"min_price": raw}
                )

                self.assertEqual(response.status_code, 200)
                self.assertContains(response, self.active.title)
                self.assertContains(response, self.free.title)

    def test_filters_come_from_the_query_string(self):
        response = self.client.get(
            reverse("listings"),
            {
                "q": "tomatoes",
                "category": self.category.slug,
                "location": "Public market",
                "min_price": "10",
                "condition": Listing.Condition.FRESH,
                "pricing": "paid",
            },
        )

        self.assertEqual(response.context["query"], "tomatoes")
        self.assertEqual(
            response.context["selected_category"], self.category.slug
        )
        self.assertEqual(response.context["selected_location"], "Public market")
        self.assertEqual(response.context["min_price"], Decimal("10"))
        self.assertIsNone(response.context["max_price"])
        self.assertContains(response, self.active.title)

    def test_a_barangay_query_matches_the_full_stored_label(self):
        PhilippinePlace.objects.create(
            psgc_code="045624035",
            level=PhilippinePlace.Level.BARANGAY,
            name="Market View",
            city_name="Lucena City",
            province_name="Quezon",
            region_name="CALABARZON",
        )
        self.make_listing(
            "Market View tomatoes",
            meetup_location="Market View, Lucena City, Quezon",
        )
        self.make_listing(
            "Dupay tomatoes",
            meetup_location="Ibabang Dupay, Lucena City, Quezon",
        )

        response = self.client.get(
            reverse("listings"), {"location": "market view"}
        )

        self.assertContains(response, "Market View tomatoes")
        self.assertNotContains(response, "Dupay tomatoes")

    def test_a_barangay_typo_still_resolves_through_the_place_table(self):
        PhilippinePlace.objects.create(
            psgc_code="045624035",
            level=PhilippinePlace.Level.BARANGAY,
            name="Market View",
            city_name="Lucena City",
            province_name="Quezon",
            region_name="CALABARZON",
        )
        self.make_listing(
            "Market View tomatoes",
            meetup_location="Market View, Lucena City, Quezon",
        )

        response = self.client.get(
            reverse("listings"), {"location": "markit view"}
        )

        self.assertContains(response, "Market View tomatoes")

    def test_browse_ignores_unknown_condition(self):
        response = self.client.get(
            reverse("listings"),
            {"condition": "not-a-condition"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, self.active.title)

    def test_browse_paginates_listings(self):
        for index in range(25):
            self.make_listing(f"Bulk listing {index}")

        first_page = self.client.get(reverse("listings"))
        second_page = self.client.get(reverse("listings"), {"page": 2})

        self.assertEqual(first_page.context["page_obj"].paginator.count, 28)
        self.assertEqual(len(first_page.context["page_obj"]), 24)
        self.assertEqual(len(second_page.context["page_obj"]), 4)

    def test_browse_offers_the_next_page_instead_of_page_links(self):
        for index in range(25):
            self.make_listing(f"Bulk listing {index}")

        first_page = self.client.get(reverse("listings"), {"q": "Bulk"})

        self.assertContains(first_page, "data-listing-sentinel")
        self.assertContains(first_page, "?q=Bulk&amp;page=2")
        self.assertNotContains(first_page, "Page 1 of")

    def test_the_last_browse_page_offers_nothing_more(self):
        for index in range(25):
            self.make_listing(f"Bulk listing {index}")

        last_page = self.client.get(
            reverse("listings"), {"q": "Bulk", "page": 2}
        )

        self.assertNotContains(last_page, "data-listing-sentinel")
        self.assertContains(last_page, "data-listing-end")
        self.assertContains(last_page, "seen every listing")

    def test_browse_count_does_not_join_likes(self):
        with CaptureQueriesContext(connection) as queries:
            self.client.get(reverse("listings"))

        count_queries = [
            query["sql"]
            for query in queries.captured_queries
            if '"__count"' in query["sql"]
        ]

        # The page count and the banner's two counts; none may join the likes
        # table, which was the slow part this test guards.
        self.assertGreaterEqual(len(count_queries), 1)
        for query in count_queries:
            self.assertNotIn("listinglike", query.lower())

    def test_detail_renders_listing(self):
        response = self.client.get(
            reverse("listing_detail", args=[self.active.public_id])
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, self.active.title)
        self.assertContains(response, self.active.description)
        self.assertContains(response, "₱100.00")
        self.assertContains(response, "Public market")
        self.assertContains(response, self.farmer.profile.public_name)

    def test_detail_shows_the_available_date(self):
        response = self.client.get(
            reverse("listing_detail", args=[self.active.public_id])
        )

        self.assertContains(response, "Available from Dec 1, 2026")

    def test_browse_offers_a_search_box_and_a_filter_dialog(self):
        response = self.client.get(reverse("listings"))

        self.assertContains(response, 'id="browse-filters"')
        self.assertContains(response, 'id="search-input"')
        self.assertContains(response, 'id="filter-dialog"')
        self.assertContains(response, "browse-search.js")
        self.assertContains(response, "All categories")

    def test_the_search_box_keeps_the_query(self):
        response = self.client.get(reverse("listings"), {"q": "tomato"})

        self.assertContains(response, 'value="tomato"')

    def test_the_filter_dialog_keeps_its_choices(self):
        response = self.client.get(reverse("listings"), {"condition": "fresh"})

        self.assertContains(
            response, '<option value="fresh" selected>Fresh Harvest</option>'
        )

    def test_the_owner_reads_owner_facing_delivery_copy(self):
        Listing.objects.filter(pk=self.active.pk).update(delivery=True)
        self.client.force_login(self.farmer)

        response = self.client.get(
            reverse("listing_detail", args=[self.active.public_id])
        )

        self.assertContains(response, "drop-off with the buyer")

    def test_a_visitor_reads_buyer_facing_delivery_copy(self):
        Listing.objects.filter(pk=self.active.pk).update(delivery=True)

        response = self.client.get(
            reverse("listing_detail", args=[self.active.public_id])
        )

        self.assertContains(response, "drop-off with the farmer")

    def test_owner_can_preview_an_expired_listing(self):
        Listing.objects.filter(pk=self.active.pk).update(
            status=Listing.Status.EXPIRED
        )
        self.client.force_login(self.farmer)

        response = self.client.get(
            reverse("listing_detail", args=[self.active.public_id])
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Your listing is currently expired.")

    def test_detail_shows_sold_out_note(self):
        self.sold_out.status_note = "Back in stock next week."
        self.sold_out.save(update_fields=["status_note"])

        response = self.client.get(
            reverse("listing_detail", args=[self.sold_out.public_id])
        )

        self.assertContains(response, "Sold out")
        self.assertContains(response, "Back in stock next week.")

    def test_detail_hides_unpublished_listings_from_public(self):
        expired = Listing.objects.create(
            available_on="2026-12-01",
            farmer=self.farmer,
            category=self.category,
            title="Expired cabbage",
            description="Sat idle.",
            price=Decimal("70.00"),
            stock_quantity=Decimal("2"),
            meetup_location="Quezon City",
            status=Listing.Status.EXPIRED,
        )
        for listing in (self.draft, self.archived, expired):
            with self.subTest(status=listing.status):
                response = self.client.get(
                    reverse("listing_detail", args=[listing.public_id])
                )
                self.assertEqual(response.status_code, 404)

    def test_owner_can_preview_unpublished_listing(self):
        self.client.force_login(self.farmer)

        response = self.client.get(
            reverse("listing_detail", args=[self.draft.public_id])
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Your listing is currently draft.")

    def test_unknown_listing_returns_404(self):
        response = self.client.get(
            reverse("listing_detail", args=[uuid.uuid4()])
        )

        self.assertEqual(response.status_code, 404)

    def test_detail_uses_storage_url_for_cover(self):
        image = ListingImage.objects.create(
            listing=self.active,
            image=uploaded_image("cover.png"),
            position=0,
        )

        response = self.client.get(
            reverse("listing_detail", args=[self.active.public_id])
        )

        self.assertContains(response, image.image.url)
        self.assertTrue(image.image.url.startswith("/media/"))

    def test_detail_gallery_shows_every_photo_in_one_strip(self):
        cover = ListingImage.objects.create(
            listing=self.active,
            image=uploaded_image("cover.png"),
            position=0,
        )
        second = ListingImage.objects.create(
            listing=self.active,
            image=uploaded_image("second.png"),
            position=1,
        )

        response = self.client.get(
            reverse("listing_detail", args=[self.active.public_id])
        )

        # Both photos are slides in the one track, cover included.
        self.assertContains(response, 'id="photo-1"', count=1)
        self.assertContains(response, 'id="photo-2"', count=1)
        self.assertContains(response, second.image.url)
        # The index under the track repeats the cover's thumbnail, because the
        # cover now shares the track instead of sitting above it.
        self.assertContains(response, cover.thumbnail.url, count=1)
        self.assertContains(response, second.thumbnail.url, count=1)
        # A thumbnail anchors to its own slide, so the index works without the
        # script that adds the arrows.
        self.assertContains(response, 'href="#photo-1"', count=1)
        self.assertContains(response, 'href="#photo-2"', count=1)
        # The counter opens on the first photo, and the full-size link follows
        # it.
        self.assertContains(response, "1 / 2")
        self.assertContains(response, f'href="{cover.image.url}"', count=1)

    def test_detail_single_photo_has_no_strip_controls(self):
        ListingImage.objects.create(
            listing=self.active,
            image=uploaded_image("only.png"),
            position=0,
        )

        response = self.client.get(
            reverse("listing_detail", args=[self.active.public_id])
        )

        # One photo has nothing to move between: no arrows, no counter, no
        # index.
        self.assertNotContains(response, "data-gallery-prev")
        self.assertNotContains(response, "data-gallery-counter")

    def test_card_shows_a_placeholder_when_location_is_missing(self):
        self.make_listing("No location squash", meetup_location="")

        response = self.client.get(reverse("listings"))

        self.assertContains(response, "No location squash")
        self.assertContains(response, "Location not set")
        # A missing location is greyed out and italic so it reads as a
        # placeholder, not as a real place.
        self.assertContains(response, "text-mute/60 italic")
        # One line always: no clamping to two lines in the card.
        self.assertNotContains(response, "line-clamp-2")
        # The price carries the unit so cards are comparable at a glance.
        self.assertContains(response, "₱100.00 / kg")

    def test_every_card_reserves_the_same_location_slot(self):
        # One card with a location and one legacy card without it.
        self.make_listing("No location squash", meetup_location="")

        response = self.client.get(reverse("listings"))
        html = response.content.decode()

        slot = "min-h-4 min-w-0 items-center gap-1 text-xs text-mute"
        cards = html.count("group flex h-full flex-col rounded-2xl")
        self.assertGreater(cards, 0)
        # The fixed-height slot is what keeps cards in a row the same size,
        # so every rendered card must carry it, not only those with a value.
        self.assertEqual(html.count(slot), cards)
        self.assertIn("grid auto-rows-fr grid-cols-2", html)

    def test_detail_shows_location_without_any_deal_method(self):
        listing = self.make_listing(
            "Pickup tomatoes",
            direct_to_market=False,
            delivery=False,
            meetup_location="Quezon City",
        )

        response = self.client.get(
            reverse("listing_detail", args=[listing.public_id])
        )

        self.assertContains(response, "Quezon City")
        self.assertContains(response, "Pickup")
        self.assertContains(response, "Contact the farmer to arrange pickup.")

    def test_detail_keeps_pickup_when_delivery_is_also_offered(self):
        listing = self.make_listing(
            "Delivery tomatoes",
            direct_to_market=False,
            delivery=True,
            meetup_location="Quezon City",
            meetup_notes="Bring your own crate.",
        )

        response = self.client.get(
            reverse("listing_detail", args=[listing.public_id])
        )

        self.assertContains(response, "Getting your order")
        self.assertContains(response, "Pickup")
        self.assertContains(response, "Quezon City")
        self.assertContains(response, "Bring your own crate.")
        self.assertContains(
            response,
            "arrange the drop-off with the farmer in chat once you agree.",
        )

    def test_owner_detail_shows_edit_and_delete_links(self):
        self.client.force_login(self.farmer)

        response = self.client.get(
            reverse("listing_detail", args=[self.active.public_id])
        )

        self.assertContains(response, "Edit listing")
        self.assertContains(response, "Delete")

    def test_browse_ignores_unknown_category(self):
        response = self.client.get(
            reverse("listings"), {"category": "not-a-category"}
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, self.active.title)
        self.assertEqual(response.context["selected_category"], "")

    def test_inactive_farmer_listings_are_hidden(self):
        self.farmer.is_active = False
        self.farmer.save(update_fields=["is_active"])

        browse = self.client.get(reverse("listings"))
        detail = self.client.get(
            reverse("listing_detail", args=[self.active.public_id])
        )

        self.assertNotContains(browse, self.active.title)
        self.assertEqual(detail.status_code, 404)

    def test_deactivated_owner_session_is_rejected(self):
        # The auth backend refuses inactive users, so an old session cannot
        # keep previewing a listing after the account is deactivated.
        self.farmer.is_active = False
        self.farmer.save(update_fields=["is_active"])
        self.client.force_login(self.farmer)

        response = self.client.get(
            reverse("listing_detail", args=[self.active.public_id])
        )

        self.assertEqual(response.status_code, 404)


class LocationSuggestionTests(TestCase):
    """The listing form's Location field searches the PSA PSGC list.

    The regression case is Lucena: "Market View" is a barangay that is absent
    from OpenStreetMap, so the form used to answer "Marketview Lucena" with the
    city alone.
    """

    def setUp(self):
        from django.core.cache import cache

        cache.clear()
        self.farmer = create_farmer("location-farmer")
        self.client.force_login(self.farmer)
        self.url = reverse("location_suggestions")
        self.market_view = PhilippinePlace.objects.create(
            psgc_code="045624035",
            level=PhilippinePlace.Level.BARANGAY,
            name="Market View",
            city_name="Lucena City",
            province_name="Quezon",
            region_name="CALABARZON",
            zip_code="4301",
        )
        PhilippinePlace.objects.create(
            psgc_code="045624000",
            level=PhilippinePlace.Level.MUNICIPALITY,
            name="Lucena City",
            province_name="Quezon",
            region_name="CALABARZON",
        )
        PhilippinePlace.objects.create(
            psgc_code="045624020",
            level=PhilippinePlace.Level.BARANGAY,
            name="Ibabang Dupay",
            city_name="Lucena City",
            province_name="Quezon",
            region_name="CALABARZON",
        )
        # PSGC names these "(Pob.)", not "(Poblacion)".
        PhilippinePlace.objects.create(
            psgc_code="045624004",
            level=PhilippinePlace.Level.BARANGAY,
            name="Barangay 4 (Pob.)",
            city_name="Lucena City",
            province_name="Quezon",
            region_name="CALABARZON",
        )
        # Real rows that made "lucena" list New Lucena first.
        PhilippinePlace.objects.create(
            psgc_code="063022000",
            level=PhilippinePlace.Level.MUNICIPALITY,
            name="New Lucena",
            province_name="Iloilo",
            region_name="Western Visayas",
        )
        PhilippinePlace.objects.create(
            psgc_code="063022001",
            level=PhilippinePlace.Level.BARANGAY,
            name="Poblacion",
            city_name="New Lucena",
            province_name="Iloilo",
            region_name="Western Visayas",
        )
        PhilippinePlace.objects.create(
            psgc_code="036916000",
            level=PhilippinePlace.Level.MUNICIPALITY,
            name="Tarlac City",
            province_name="Tarlac",
            region_name="Central Luzon",
        )

    def labels(self, query):
        response = self.client.get(self.url, {"q": query})

        self.assertEqual(response.status_code, 200)
        return [item["label"] for item in response.json()["suggestions"]]

    def test_marketview_lucena_finds_the_barangay(self):
        labels = self.labels("marketview lucena")

        self.assertEqual(labels[0], "Market View, Lucena City, Quezon")

    def test_run_together_spelling_matches_a_spaced_name(self):
        self.assertIn("Market View, Lucena City, Quezon", self.labels("marketview"))

    def test_spaced_and_misspelled_spellings_still_match(self):
        for query in ("market view lucena", "markettview lucena"):
            with self.subTest(query=query):
                self.assertIn(
                    "Market View, Lucena City, Quezon",
                    self.labels(query),
                )

    def test_a_parent_token_narrows_the_list(self):
        self.assertNotIn(
            "Market View, Lucena City, Quezon",
            self.labels("marketview tarlac"),
        )

    def test_barangay_names_with_abbreviations_and_numbers_match(self):
        for query in ("barangay 4 lucena", "ibabang dupay lucena", "ibabng dupay lucena"):
            with self.subTest(query=query):
                labels = self.labels(query)
                self.assertTrue(labels, query)

    def test_city_outranks_similarly_named_places(self):
        labels = self.labels("lucena")

        self.assertEqual(labels[0], "Lucena City, Quezon")
        self.assertIn("New Lucena, Iloilo", labels)
        self.assertLess(
            labels.index("Lucena City, Quezon"),
            labels.index("New Lucena, Iloilo"),
        )

    def test_suggestions_are_capped_and_need_two_characters(self):
        self.assertEqual(self.labels("l"), [])
        self.assertLessEqual(len(self.labels("lucena")), 8)

    def test_anonymous_visitors_are_served(self):
        """The browse filter offers places to a visitor who is not signed in."""

        response = self.client.get(self.url, {"q": "lucena"})
        self.client.logout()
        anonymous = self.client.get(self.url, {"q": "lucena"})

        self.assertEqual(response.status_code, 200)
        self.assertEqual(anonymous.status_code, 200)
        self.assertTrue(anonymous.json()["suggestions"])

    @override_settings(
        MARKETPLACE_RATE_LIMITS_ENABLED=True,
        LOCATION_SUGGEST_RATE=(1, 60),
    )
    def test_lookup_is_throttled_per_client(self):
        from django.core.cache import cache

        cache.clear()
        first = self.client.get(self.url, {"q": "lucena"})
        second = self.client.get(self.url, {"q": "lucena"})

        # Signed-in visitors are counted per account, not per address, so a
        # different farmer is still served.
        self.client.force_login(create_farmer("location-other"))
        other = self.client.get(self.url, {"q": "lucena"})

        self.assertEqual(first.status_code, 200)
        self.assertEqual(second.status_code, 429)
        self.assertIn("Retry-After", second)
        self.assertEqual(other.status_code, 200)

    def test_an_empty_dataset_returns_no_suggestions(self):
        PhilippinePlace.objects.all().delete()

        self.assertEqual(self.labels("lucena"), [])

    def test_label_fits_the_location_field(self):
        PhilippinePlace.objects.create(
            psgc_code="999999999",
            level=PhilippinePlace.Level.BARANGAY,
            name="N" * 120,
            city_name="C" * 120,
            province_name="P" * 120,
            region_name="Region",
        )

        labels = self.labels("n" * 120)

        self.assertTrue(labels)
        self.assertLessEqual(len(labels[0]), 255)


class NearbyMarketsTests(TestCase):
    """The listing form's "Direct to market" panel reads local market data.

    The anchor is the typed Location (a ``PhilippinePlace`` row), and the
    markets come from the committed Overpass snapshot rather than a live
    browser call, which used to take about 30 seconds and could fail.
    """

    def setUp(self):
        from django.core.cache import cache

        cache.clear()
        self.farmer = create_farmer("market-farmer")
        self.client.force_login(self.farmer)
        self.url = reverse("nearby_markets")
        self.lucena = PhilippinePlace.objects.create(
            psgc_code="045624000",
            level=PhilippinePlace.Level.MUNICIPALITY,
            name="Lucena City",
            province_name="Quezon",
            region_name="CALABARZON",
            latitude=Decimal("13.933300"),
            longitude=Decimal("121.616700"),
        )
        self.make_market("Lucena Public Market", "13.943300", "121.626700")
        self.make_market("Talipapa sa Bayan", "13.923300", "121.616700")
        self.make_market("Far Market", "14.233300", "121.616700")
        self.make_market("Distant Market", "14.533300", "121.616700")

    def make_market(self, name, latitude, longitude, osm_id=None):
        return PublicMarket.objects.create(
            osm_type=PublicMarket.OsmType.NODE,
            osm_id=osm_id or PublicMarket.objects.count() + 1,
            name=name,
            latitude=Decimal(latitude),
            longitude=Decimal(longitude),
        )

    def markets(self, query="Lucena City, Quezon"):
        response = self.client.get(self.url, {"location": query})

        self.assertEqual(response.status_code, 200)
        return response.json()

    def test_anonymous_visitors_are_sent_to_login(self):
        self.client.logout()

        response = self.client.get(self.url, {"location": "Lucena City"})

        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse("account_login"), response.url)

    def test_only_get_is_allowed(self):
        response = self.client.post(self.url, {"location": "Lucena City"})

        self.assertEqual(response.status_code, 405)

    def test_markets_within_the_radius_are_nearest_first(self):
        payload = self.markets()

        self.assertEqual(payload["radius_km"], 25)
        self.assertEqual(payload["location"]["label"], "Lucena City, Quezon")
        self.assertEqual(
            [market["name"] for market in payload["markets"]],
            ["Talipapa sa Bayan", "Lucena Public Market"],
        )
        self.assertTrue(all(market["id"] for market in payload["markets"]))
        distances = [market["distance_km"] for market in payload["markets"]]
        self.assertEqual(distances, sorted(distances))
        self.assertAlmostEqual(distances[0], 1.1, delta=0.1)

    def test_polygon_markets_without_a_top_level_position_still_import(self):
        # Ways carry their point in ``center``; reading only lat/lon gave the
        # old panel "NaN km" for most markets.
        row = import_markets.element_to_row(
            {
                "type": "way",
                "id": 123,
                "center": {"lat": 13.94, "lon": 121.62},
                "tags": {"name": "  Lucena   Grand Terminal Market "},
            }
        )

        self.assertEqual(row["name"], "Lucena Grand Terminal Market")
        self.assertEqual(row["osm_type"], "way")
        self.assertEqual(float(row["latitude"]), 13.94)

    def test_unnamed_and_positionless_elements_are_skipped(self):
        self.assertIsNone(
            import_markets.element_to_row(
                {"type": "way", "id": 1, "center": {"lat": 1, "lon": 2}}
            )
        )
        self.assertIsNone(
            import_markets.element_to_row(
                {"type": "node", "id": 2, "tags": {"name": "Nowhere"}}
            )
        )

    def test_radius_widens_once_when_nothing_is_close(self):
        PublicMarket.objects.filter(name__in=["Talipapa sa Bayan", "Lucena Public Market"]).delete()

        payload = self.markets()

        self.assertEqual(payload["radius_km"], 50)
        self.assertEqual(
            [market["name"] for market in payload["markets"]],
            ["Far Market"],
        )

    def test_no_markets_within_the_wide_radius_is_an_empty_list(self):
        PublicMarket.objects.exclude(name="Distant Market").delete()

        payload = self.markets()

        self.assertEqual(payload["radius_km"], 50)
        self.assertEqual(payload["markets"], [])

    def test_an_empty_market_table_is_supported(self):
        PublicMarket.objects.all().delete()

        payload = self.markets()

        self.assertEqual(payload["markets"], [])
        self.assertIsNotNone(payload["location"])

    def test_a_missing_location_returns_no_anchor(self):
        payload = self.markets(query="")

        self.assertIsNone(payload["location"])
        self.assertEqual(payload["markets"], [])

    def test_an_unrecognised_location_returns_no_anchor(self):
        payload = self.markets(query="Atlantis")

        self.assertIsNone(payload["location"])
        self.assertEqual(payload["markets"], [])

    def test_a_place_without_coordinates_cannot_anchor_the_lookup(self):
        PhilippinePlace.objects.create(
            psgc_code="999999001",
            level=PhilippinePlace.Level.MUNICIPALITY,
            name="Atlantis",
            province_name="Nowhere",
        )

        payload = self.markets(query="Atlantis")

        self.assertIsNone(payload["location"])

    def test_the_stored_location_label_wins_over_similar_places(self):
        # A barangay's label is what the autocomplete writes into the field.
        PhilippinePlace.objects.create(
            psgc_code="045624035",
            level=PhilippinePlace.Level.BARANGAY,
            name="Market View",
            city_name="Lucena City",
            province_name="Quezon",
            region_name="CALABARZON",
            latitude=Decimal("13.937300"),
            longitude=Decimal("121.617000"),
        )

        payload = self.markets(query="Market View, Lucena City, Quezon")

        self.assertEqual(
            payload["location"]["label"],
            "Market View, Lucena City, Quezon",
        )

    @override_settings(
        MARKETPLACE_RATE_LIMITS_ENABLED=True,
        LOCATION_SUGGEST_RATE=(1, 60),
    )
    def test_lookup_is_throttled_per_client(self):
        from django.core.cache import cache

        cache.clear()
        first = self.client.get(self.url, {"location": "Lucena City"})
        second = self.client.get(self.url, {"location": "Lucena City"})

        self.client.force_login(create_farmer("market-other"))
        other = self.client.get(self.url, {"location": "Lucena City"})

        self.assertEqual(first.status_code, 200)
        self.assertEqual(second.status_code, 429)
        self.assertIn("Retry-After", second)
        self.assertEqual(other.status_code, 200)

    def test_import_command_is_idempotent(self):
        snapshot = Path(tempfile.mkdtemp()) / "markets.csv"
        snapshot.write_text(
            "name,osm_type,osm_id,latitude,longitude,city_name,province_name\n"
            "Lucena Public Market,node,900,13.943300,121.626700,Lucena City,Quezon\n",
            encoding="utf-8",
        )
        out = StringIO()

        call_command("import_public_markets", path=str(snapshot), stdout=out)
        call_command("import_public_markets", path=str(snapshot), stdout=out)

        market = PublicMarket.objects.get(osm_type="node", osm_id=900)
        self.assertEqual(market.name, "Lucena Public Market")
        self.assertEqual(
            PublicMarket.objects.filter(osm_id=900).count(),
            1,
        )
        shutil.rmtree(snapshot.parent, ignore_errors=True)

    def test_the_form_no_longer_asks_the_browser_for_markets(self):
        response = self.client.get(reverse("listing_create"))
        html = response.content.decode()

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "market-status")
        self.assertContains(response, "market-retry")
        self.assertNotIn("navigator.geolocation", html)
        self.assertNotIn("overpass-api.de", html)
        self.assertIn(reverse("nearby_markets"), html)


class MarketSelectionTests(TestCase):
    """Direct to market names at least one market, and the detail page lists them."""

    def setUp(self):
        self.farmer = create_farmer("market-choice-farmer")
        self.category = Category.objects.create(name="Choice Produce")
        self.market = PublicMarket.objects.create(
            osm_type=PublicMarket.OsmType.WAY,
            osm_id=7001,
            name="Lucena Public Market",
            latitude=Decimal("13.937300"),
            longitude=Decimal("121.617000"),
        )
        self.other_market = PublicMarket.objects.create(
            osm_type=PublicMarket.OsmType.NODE,
            osm_id=7002,
            name="Talipapa sa Bayan",
            latitude=Decimal("13.943300"),
            longitude=Decimal("121.626700"),
        )

    def form_data(self, **overrides):
        data = {
            "title": "Market tomatoes",
            "category": self.category.pk,
            "condition": Listing.Condition.FRESH,
            "description": "Picked this morning.",
            "price": "120.00",
            "unit": Listing.Unit.KILOGRAM,
            "stock_quantity": "25",
            # Draft keeps photo uploads out of the validation tests; photo
            # handling has its own suite.
            "status": Listing.Status.DRAFT,
            "available_on": "2026-12-01",
            "meetup_location": "Lucena City, Quezon",
        }
        data.update(overrides)
        return data

    def make_listing(self, markets=(), **overrides):
        data = {
            "farmer": self.farmer,
            "category": self.category,
            "title": "Market tomatoes",
            "description": "Picked this morning.",
            "price": Decimal("120.00"),
            "stock_quantity": Decimal("25"),
            "available_on": "2026-12-01",
            "meetup_location": "Lucena City, Quezon",
        }
        data.update(overrides)
        listing = Listing.objects.create(**data)
        listing.markets.set(markets)
        return listing

    def test_direct_to_market_requires_a_choice(self):
        form = ListingForm(data=self.form_data(direct_to_market="on"))

        self.assertFalse(form.is_valid())
        self.assertEqual(
            form.errors["markets"],
            ["Pick at least one market or turn off Direct to market."],
        )

    def test_several_markets_can_be_chosen(self):
        form = ListingForm(
            data=self.form_data(
                direct_to_market="on",
                markets=[self.market.pk, self.other_market.pk],
            ),
            instance=Listing(farmer=self.farmer),
        )

        self.assertTrue(form.is_valid(), form.errors)
        listing = form.save()
        self.assertCountEqual(
            listing.markets.values_list("pk", flat=True),
            [self.market.pk, self.other_market.pk],
        )

    def test_turning_the_toggle_off_clears_every_market(self):
        listing = self.make_listing(
            markets=[self.market, self.other_market],
            direct_to_market=True,
        )
        form = ListingForm(
            data=self.form_data(markets=[self.market.pk, self.other_market.pk]),
            instance=listing,
        )

        self.assertTrue(form.is_valid(), form.errors)
        form.save()
        listing.refresh_from_db()
        self.assertFalse(listing.direct_to_market)
        self.assertFalse(listing.markets.exists())

    def test_turning_the_toggle_off_without_a_market_is_valid(self):
        form = ListingForm(
            data=self.form_data(),
            instance=Listing(farmer=self.farmer),
        )

        self.assertTrue(form.is_valid(), form.errors)

    def test_detail_lists_every_market(self):
        listing = self.make_listing(
            markets=[self.market, self.other_market],
            direct_to_market=True,
        )

        response = self.client.get(
            reverse("listing_detail", args=[listing.public_id])
        )

        # Each market is its own pill, so the names are asserted separately.
        self.assertContains(response, "Getting your order")
        self.assertContains(response, "Direct to market")
        self.assertContains(response, "Lucena Public Market")
        self.assertContains(response, "Talipapa sa Bayan")

    def test_a_legacy_listing_keeps_the_bare_label(self):
        listing = self.make_listing(direct_to_market=True)

        response = self.client.get(
            reverse("listing_detail", args=[listing.public_id])
        )

        self.assertContains(response, "Direct to market")
        self.assertNotContains(response, "Direct to market —")

    def test_removing_a_market_removes_only_that_membership(self):
        listing = self.make_listing(
            markets=[self.market, self.other_market],
            direct_to_market=True,
        )

        self.market.delete()
        listing.refresh_from_db()

        self.assertEqual(
            list(listing.markets.values_list("pk", flat=True)),
            [self.other_market.pk],
        )
        self.assertTrue(listing.direct_to_market)

    def test_the_panel_renders_saved_markets_checked(self):
        listing = self.make_listing(
            markets=[self.market, self.other_market],
            direct_to_market=True,
        )
        self.client.force_login(self.farmer)

        response = self.client.get(
            reverse("listing_update", args=[listing.public_id])
        )

        self.assertContains(
            response,
            f'data-selected-markets="{self.market.pk},{self.other_market.pk}"',
        )
        self.assertContains(
            response,
            f'value="{self.market.pk}" checked',
        )
        self.assertContains(response, self.other_market.name)

    def test_a_rejected_post_keeps_the_ticked_markets(self):
        form = ListingForm(
            data=self.form_data(
                direct_to_market="on",
                markets=[self.other_market.pk],
                # Active needs a photo, so this POST is rejected.
                status=Listing.Status.ACTIVE,
            ),
            instance=Listing(farmer=self.farmer),
        )

        self.assertFalse(form.is_valid())
        self.assertEqual(
            form.selected_market_ids,
            [str(self.other_market.pk)],
        )


class ListingLikeViewTests(TestCase):
    def setUp(self):
        self.farmer = create_farmer("like-farmer")
        self.buyer = User.objects.create_user(
            "like-buyer",
            email="like-buyer@example.com",
            password="temporary-pass-1",
        )
        self.other_buyer = User.objects.create_user(
            "other-like-buyer",
            email="other-like-buyer@example.com",
            password="temporary-pass-1",
        )
        self.category = Category.objects.create(name="Like Produce")
        self.listing = self.make_listing("Liked tomatoes")
        self.other_listing = self.make_listing("Other tomatoes")
        self.draft = self.make_listing(
            "Draft tomatoes",
            status=Listing.Status.DRAFT,
        )

    def make_listing(self, title, **overrides):
        data = {
            "farmer": self.farmer,
            "category": self.category,
            "title": title,
            "description": "Fresh from the farm.",
            "price": Decimal("100.00"),
            "stock_quantity": Decimal("10"),
            "available_on": "2026-12-01",
        }
        data.update(overrides)
        return Listing.objects.create(**data)

    def like_url(self, listing):
        return reverse("listing_like_toggle", args=[listing.public_id])

    def detail_url(self, listing):
        return reverse("listing_detail", args=[listing.public_id])

    def test_htmx_self_save_reports_the_error_on_the_response(self):
        """Only the like control is swapped, so the refusal travels with it."""

        self.client.force_login(self.farmer)

        response = self.client.post(
            self.like_url(self.listing),
            {"liked": "1", "next": self.detail_url(self.listing)},
            headers={"HX-Request": "true"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response["X-Flash-Message"],
            "You cannot save your own listing.",
        )
        self.assertEqual(response["X-Flash-Level"], "error")
        self.assertFalse(
            ListingLike.objects.filter(
                user=self.farmer, listing=self.listing
            ).exists()
        )

    def test_plain_self_save_still_queues_a_message(self):
        self.client.force_login(self.farmer)

        response = self.client.post(
            self.like_url(self.listing),
            {"liked": "1", "next": self.detail_url(self.listing)},
            follow=True,
        )

        self.assertContains(response, "You cannot save your own listing.")
        self.assertContains(response, 'class="flash flash--error"')

    def test_like_toggle_requires_login(self):
        response = self.client.post(self.like_url(self.listing))

        self.assertRedirects(
            response,
            f"{reverse('account_login')}?{urlencode({'next': self.detail_url(self.listing)})}",
        )
        self.assertFalse(ListingLike.objects.exists())

    def test_like_toggle_saves_listing(self):
        self.client.force_login(self.buyer)

        response = self.client.post(self.like_url(self.listing))

        self.assertRedirects(response, self.detail_url(self.listing))
        self.assertTrue(
            ListingLike.objects.filter(
                user=self.buyer,
                listing=self.listing,
            ).exists()
        )
        detail = self.client.get(self.detail_url(self.listing))
        self.assertContains(detail, "♥ Saved")

    def test_like_toggle_is_idempotent_for_the_same_state(self):
        self.client.force_login(self.buyer)
        url = self.like_url(self.listing)
        data = {"liked": "1", "next": self.detail_url(self.listing)}

        first = self.client.post(url, data)
        second = self.client.post(url, data)

        self.assertRedirects(first, self.detail_url(self.listing))
        self.assertRedirects(second, self.detail_url(self.listing))
        self.assertEqual(
            ListingLike.objects.filter(
                user=self.buyer,
                listing=self.listing,
            ).count(),
            1,
        )

    def test_second_toggle_removes_like(self):
        ListingLike.objects.create(user=self.buyer, listing=self.listing)
        self.client.force_login(self.buyer)

        response = self.client.post(self.like_url(self.listing))

        self.assertRedirects(response, self.detail_url(self.listing))
        self.assertFalse(
            ListingLike.objects.filter(
                user=self.buyer,
                listing=self.listing,
            ).exists()
        )
        detail = self.client.get(self.detail_url(self.listing))
        self.assertContains(detail, "♡ Save")

    def test_like_toggle_redirects_to_posted_next(self):
        self.client.force_login(self.buyer)

        response = self.client.post(
            self.like_url(self.listing),
            {"next": reverse("liked_listings")},
        )

        self.assertRedirects(
            response,
            reverse("liked_listings"),
            fetch_redirect_response=False,
        )

    def test_like_toggle_falls_back_to_safe_referer(self):
        self.client.force_login(self.buyer)

        response = self.client.post(
            self.like_url(self.listing),
            headers={"referer": reverse("liked_listings")},
        )

        self.assertRedirects(
            response,
            reverse("liked_listings"),
            fetch_redirect_response=False,
        )

    def test_like_toggle_ignores_external_next(self):
        self.client.force_login(self.buyer)

        response = self.client.post(
            self.like_url(self.listing),
            {"next": "https://evil.example/steal"},
        )

        self.assertRedirects(
            response,
            self.detail_url(self.listing),
            fetch_redirect_response=False,
        )

    def test_like_toggle_returns_partial_for_htmx(self):
        self.client.force_login(self.buyer)

        response = self.client.post(
            self.like_url(self.listing),
            headers={"HX-Request": "true"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "listings/_like_button.html")
        self.assertContains(response, "♥ Saved")
        self.assertTrue(response.context["is_liked"])

    def test_like_toggle_returns_compact_partial_for_card_htmx(self):
        self.client.force_login(self.buyer)

        response = self.client.post(
            self.like_url(self.listing),
            {"compact": "1"},
            headers={"HX-Request": "true"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "listings/_like_button.html")
        self.assertContains(response, "♥ Saved")
        self.assertContains(response, "sr-only")
        self.assertTrue(response.context["compact"])

    def test_like_toggle_partial_reports_the_new_saves_total(self):
        ListingLike.objects.create(user=self.buyer, listing=self.listing)
        ListingLike.objects.create(user=self.other_buyer, listing=self.listing)
        self.client.force_login(self.buyer)

        response = self.client.post(
            self.like_url(self.listing),
            {"compact": "1", "liked": "1"},
            headers={"HX-Request": "true"},
        )

        self.assertContains(response, 'data-likes-total="2"')
        self.assertContains(response, 'data-liked="1"')
        self.assertContains(
            response,
            f'data-listing-id="{self.listing.public_id}"',
        )

    def test_like_toggle_rejects_get(self):
        self.client.force_login(self.buyer)

        response = self.client.get(self.like_url(self.listing))

        self.assertEqual(response.status_code, 405)
        self.assertFalse(ListingLike.objects.exists())

    def test_unpublished_listing_cannot_be_liked(self):
        self.client.force_login(self.buyer)

        response = self.client.post(self.like_url(self.draft))

        self.assertEqual(response.status_code, 404)
        self.assertFalse(ListingLike.objects.exists())

    def test_liked_listings_requires_login(self):
        response = self.client.get(reverse("liked_listings"))

        self.assertRedirects(
            response,
            f"{reverse('account_login')}?next={reverse('liked_listings')}",
        )

    def test_liked_listings_shows_only_own_saved_listings(self):
        ListingLike.objects.create(user=self.buyer, listing=self.listing)
        ListingLike.objects.create(
            user=self.other_buyer,
            listing=self.other_listing,
        )
        ListingLike.objects.create(user=self.buyer, listing=self.draft)
        self.client.force_login(self.buyer)

        response = self.client.get(reverse("liked_listings"))

        self.assertContains(response, self.listing.title)
        self.assertNotContains(response, self.other_listing.title)
        self.assertNotContains(response, self.draft.title)

    def test_liked_listings_hides_expired_listings(self):
        expired = self.make_listing(
            "Expired saved tomatoes",
            status=Listing.Status.EXPIRED,
        )
        ListingLike.objects.create(user=self.buyer, listing=expired)
        self.client.force_login(self.buyer)

        response = self.client.get(reverse("liked_listings"))

        self.assertNotContains(response, expired.title)

    def test_liked_listings_keeps_sold_out_listings(self):
        sold_out = self.make_listing(
            "Sold out tomatoes",
            status=Listing.Status.SOLD_OUT,
            status_note="Back next week.",
        )
        ListingLike.objects.create(user=self.buyer, listing=sold_out)
        self.client.force_login(self.buyer)

        response = self.client.get(reverse("liked_listings"))

        self.assertContains(response, sold_out.title)
        self.assertContains(response, "Sold out")
        self.assertContains(response, "Back next week.")

    def test_liked_listings_counts_all_likes(self):
        ListingLike.objects.create(user=self.buyer, listing=self.listing)
        ListingLike.objects.create(
            user=self.other_buyer,
            listing=self.listing,
        )
        self.client.force_login(self.buyer)

        response = self.client.get(reverse("liked_listings"))

        self.assertContains(response, "2 saves")

    def test_liked_listings_fragment_renders_only_the_saved_grid(self):
        ListingLike.objects.create(user=self.buyer, listing=self.listing)
        self.client.force_login(self.buyer)

        response = self.client.get(
            reverse("liked_listings"),
            headers={"X-Saved-Fragment": "1"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "listings/_saved_results.html")
        self.assertContains(response, self.listing.title)
        self.assertNotContains(response, "<!doctype html>")

    def test_liked_listings_fragment_shows_the_empty_state(self):
        self.client.force_login(self.buyer)

        response = self.client.get(
            reverse("liked_listings"),
            headers={"X-Saved-Fragment": "1"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "You have not saved any listings yet.")

    def test_liked_listings_paginates(self):
        ListingLike.objects.create(user=self.buyer, listing=self.listing)
        for index in range(LISTINGS_PER_PAGE):
            listing = self.make_listing(f"Saved listing {index}")
            ListingLike.objects.create(user=self.buyer, listing=listing)
        self.client.force_login(self.buyer)

        first_page = self.client.get(reverse("liked_listings"))
        second_page = self.client.get(reverse("liked_listings"), {"page": 2})

        self.assertEqual(
            first_page.context["page_obj"].paginator.count,
            LISTINGS_PER_PAGE + 1,
        )
        self.assertEqual(
            len(first_page.context["listings"]),
            LISTINGS_PER_PAGE,
        )
        self.assertEqual(len(second_page.context["listings"]), 1)
        self.assertContains(first_page, "Page 1 of 2")
        self.assertContains(second_page, "Page 2 of 2")

    def test_liked_listings_orders_ties_by_newest_id(self):
        first_like = ListingLike.objects.create(
            user=self.buyer,
            listing=self.listing,
        )
        second_like = ListingLike.objects.create(
            user=self.buyer,
            listing=self.other_listing,
        )
        ListingLike.objects.filter(
            pk__in=[first_like.pk, second_like.pk]
        ).update(created_at=timezone.now())

        with tempfile.TemporaryDirectory() as template_root:
            template_dir = Path(template_root) / "listings"
            template_dir.mkdir()
            (template_dir / "liked_listings.html").write_text(
                "{% for listing in listings %}{{ listing.pk }} {% endfor %}",
                encoding="utf-8",
            )
            templates = [
                {
                    "BACKEND": (
                        "django.template.backends.django.DjangoTemplates"
                    ),
                    "DIRS": [template_root],
                    "APP_DIRS": False,
                    "OPTIONS": {},
                }
            ]

            self.client.force_login(self.buyer)
            with override_settings(TEMPLATES=templates):
                response = self.client.get(reverse("liked_listings"))

        self.assertEqual(
            response.content.decode().split(),
            [str(self.other_listing.pk), str(self.listing.pk)],
        )


    def test_explicit_state_makes_repeats_idempotent(self):
        self.client.force_login(self.buyer)

        for _ in range(2):
            self.client.post(self.like_url(self.listing), {"liked": "1"})

        self.assertEqual(
            ListingLike.objects.filter(
                user=self.buyer, listing=self.listing
            ).count(),
            1,
        )

        self.client.post(self.like_url(self.listing), {"liked": "0"})
        self.assertFalse(
            ListingLike.objects.filter(
                user=self.buyer, listing=self.listing
            ).exists()
        )

    def test_owner_cannot_save_own_listing(self):
        self.client.force_login(self.farmer)

        response = self.client.post(
            self.like_url(self.listing), {"liked": "1"}
        )

        self.assertRedirects(response, self.detail_url(self.listing))
        self.assertFalse(ListingLike.objects.exists())

    def test_saved_listing_can_be_removed_after_archiving(self):
        ListingLike.objects.create(user=self.buyer, listing=self.listing)
        self.listing.status = Listing.Status.ARCHIVED
        self.listing.save(update_fields=["status"])
        self.client.force_login(self.buyer)

        response = self.client.post(
            self.like_url(self.listing), {"liked": "0"}
        )

        self.assertRedirects(
            response,
            self.detail_url(self.listing),
            fetch_redirect_response=False,
        )
        self.assertFalse(
            ListingLike.objects.filter(
                user=self.buyer, listing=self.listing
            ).exists()
        )

    @override_settings(
        MARKETPLACE_RATE_LIMITS_ENABLED=True,
        LIKE_RATE=(1, 60),
    )
    def test_like_is_throttled(self):
        from django.core.cache import cache

        cache.clear()
        self.client.force_login(self.buyer)

        first = self.client.post(self.like_url(self.listing), {"liked": "1"})
        second = self.client.post(self.other_listing and self.like_url(self.other_listing), {"liked": "1"})

        self.assertEqual(first.status_code, 302)
        self.assertEqual(second.status_code, 429)

    def test_anonymous_like_returns_to_a_getable_page(self):
        response = self.client.post(
            self.like_url(self.listing), {"next": self.detail_url(self.listing)}
        )

        self.assertRedirects(
            response,
            f"{reverse('account_login')}?{urlencode({'next': self.detail_url(self.listing)})}",
        )


class ListingAdminTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_superuser(
            "admin",
            email="admin@example.com",
            password="temporary-pass-1",
        )
        enable_totp(self.admin)
        self.farmer = create_farmer()
        self.buyer = User.objects.create_user(
            "admin-buyer",
            email="admin-buyer@example.com",
            password="temporary-pass-1",
        )
        self.category = Category.objects.create(name="Admin Produce")
        self.listing = Listing.objects.create(
            available_on="2026-12-01",
            farmer=self.farmer,
            category=self.category,
            title="Admin tomatoes",
            description="Fresh from the farm.",
            price=Decimal("120.00"),
        )
        ListingLike.objects.create(user=self.buyer, listing=self.listing)
        self.client.force_login(self.admin)

    def test_admin_changelists_render(self):
        pages = (
            reverse("admin:listings_category_changelist"),
            reverse("admin:listings_listing_changelist"),
            reverse("admin:listings_listingimage_changelist"),
            reverse("admin:listings_listinglike_changelist"),
        )

        for url in pages:
            with self.subTest(url=url):
                response = self.client.get(url)
                self.assertEqual(response.status_code, 200)

    def test_image_inline_caps_at_the_shared_limit(self):
        from .admin import ListingImageInline

        self.assertEqual(ListingImageInline.max_num, Listing.MAX_IMAGES)

    def test_listing_change_page_renders_images_and_likes(self):
        response = self.client.get(
            reverse("admin:listings_listing_change", args=[self.listing.pk])
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Admin tomatoes")
        self.assertContains(response, "Likes")


class ListingLikeTests(TestCase):
    def setUp(self):
        self.farmer = create_farmer()
        self.user = User.objects.create_user(
            "buyer",
            email="buyer@example.com",
            password="temporary-pass-1",
        )
        self.category = Category.objects.create(name="Test Produce")
        self.listing = Listing.objects.create(
            available_on="2026-12-01",
            farmer=self.farmer,
            category=self.category,
            title="Test tomatoes",
            description="Fresh from the farm.",
            price=Decimal("120.00"),
        )

    def test_a_user_can_like_a_listing_only_once(self):
        ListingLike.objects.create(user=self.user, listing=self.listing)

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                ListingLike.objects.create(user=self.user, listing=self.listing)

        self.assertEqual(self.listing.likes.count(), 1)

    def test_listing_delete_removes_likes(self):
        ListingLike.objects.create(user=self.user, listing=self.listing)

        self.listing.delete()

        self.assertFalse(ListingLike.objects.exists())


class CategoryPhotoLookupTests(TestCase):
    """A subcategory name resolves only to an article that names it."""

    def test_a_name_matches_its_article_and_a_glossed_title(self):
        self.assertTrue(title_matches("Beeswax", "Beeswax"))
        self.assertTrue(title_matches("balut", "Balut (food)"))
        self.assertTrue(title_matches("Pork belly", "pork  belly"))

    def test_a_longer_unrelated_title_is_refused(self):
        self.assertFalse(title_matches("Sardine", "Sardine run"))
        self.assertFalse(title_matches("Meat", "Meatball"))
        self.assertFalse(title_matches("", "Balut"))

    def test_clean_name_drops_the_filipino_gloss(self):
        self.assertEqual(
            clean_name("Copra Meal (Sapal ng Niyog)"), "Copra Meal"
        )
        self.assertEqual(clean_name("Honey"), "Honey")


class WikimediaRetryTests(TestCase):
    """A throttled request is retried, not read as a missing photograph."""

    def test_a_429_is_retried_and_then_read(self):
        from . import demo_photos

        refused = urllib.error.HTTPError(
            "https://en.wikipedia.org/w/api.php",
            429,
            "Too Many Requests",
            {"Retry-After": "0"},
            None,
        )
        answer = mock.MagicMock()
        answer.__enter__.return_value = answer
        answer.read.return_value = b'{"ok": true}'

        with mock.patch.object(
            demo_photos.urllib.request,
            "urlopen",
            side_effect=[refused, answer],
        ) as opener, mock.patch.object(demo_photos.time, "sleep") as sleeper:
            payload = demo_photos._get_json(
                "https://en.wikipedia.org/w/api.php"
            )

        self.assertEqual(payload, {"ok": True})
        self.assertEqual(opener.call_count, 2)
        # One wait paces the next request, one waits out the refusal.
        self.assertIn(mock.call(2.0), sleeper.call_args_list)

    def test_two_requests_in_a_second_are_spaced_out(self):
        from . import demo_photos

        previous = demo_photos._last_request_at
        self.addCleanup(setattr, demo_photos, "_last_request_at", previous)
        demo_photos._last_request_at = 100.0

        with mock.patch.object(
            demo_photos.time, "monotonic", return_value=100.2
        ), mock.patch.object(demo_photos.time, "sleep") as sleeper:
            demo_photos._pace()

        sleeper.assert_called_once()
        self.assertAlmostEqual(sleeper.call_args[0][0], 0.8, places=1)

    def test_a_request_after_a_second_waits_for_nothing(self):
        from . import demo_photos

        previous = demo_photos._last_request_at
        self.addCleanup(setattr, demo_photos, "_last_request_at", previous)
        demo_photos._last_request_at = 100.0

        with mock.patch.object(
            demo_photos.time, "monotonic", return_value=101.5
        ), mock.patch.object(demo_photos.time, "sleep") as sleeper:
            demo_photos._pace()

        sleeper.assert_not_called()

    def test_a_missing_page_is_not_retried(self):
        from . import demo_photos

        missing = urllib.error.HTTPError(
            "https://en.wikipedia.org/w/api.php", 404, "Not Found", {}, None
        )
        with mock.patch.object(
            demo_photos.urllib.request, "urlopen", side_effect=missing
        ) as opener, mock.patch.object(demo_photos.time, "sleep"):
            with self.assertRaises(urllib.error.HTTPError):
                demo_photos._get_json("https://en.wikipedia.org/w/api.php")

        self.assertEqual(opener.call_count, 1)


class FetchCategoryPhotosScopeTests(TestCase):
    """Subcategories get a photograph, and the credits record it."""

    def setUp(self):
        self.media_root = tempfile.mkdtemp()
        self.media_override = override_settings(MEDIA_ROOT=self.media_root)
        self.media_override.enable()
        self.addCleanup(self.media_override.disable)
        self.addCleanup(shutil.rmtree, self.media_root, ignore_errors=True)

        credits_dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, credits_dir, ignore_errors=True)
        self.credits_path = Path(credits_dir) / "category_photo_credits.json"

        for target, value in (
            ("CREDITS_PATH", self.credits_path),
            ("COMMONS_PAUSE", 0),
            (
                "subject_photo",
                lambda article: (
                    image_bytes(),
                    {
                        "article": article,
                        "file": f"{article}.jpg",
                        "licence": "CC BY-SA 3.0",
                        "author": "Test",
                        "page": "https://commons.wikimedia.org/wiki/File:Test.jpg",
                    },
                ),
            ),
            ("find_article", lambda name: "Tomato"),
        ):
            patcher = mock.patch.object(fetch_category_photos, target, value)
            patcher.start()
            self.addCleanup(patcher.stop)

        self.parent = Category.objects.get(slug="vegetables")
        self.child = Category.objects.create(name="Scope Tomato", parent=self.parent)

    def credits(self):
        return json.loads(self.credits_path.read_text())

    def test_a_subcategory_is_photographed_and_credited(self):
        call_command(
            "fetch_category_photos", stdout=StringIO(), stderr=StringIO()
        )

        self.parent.refresh_from_db()
        self.child.refresh_from_db()
        self.assertTrue(self.parent.icon)
        self.assertTrue(self.child.icon)
        self.assertEqual(self.credits()[self.child.slug]["stored"], self.child.icon.name)

    def test_parents_only_leaves_a_subcategory_alone(self):
        call_command(
            "fetch_category_photos",
            "--parents-only",
            stdout=StringIO(),
            stderr=StringIO(),
        )

        self.parent.refresh_from_db()
        self.child.refresh_from_db()
        self.assertTrue(self.parent.icon)
        self.assertFalse(self.child.icon)

    def test_the_index_draws_a_subcategory_photograph(self):
        name = Path(self.media_root) / "categories/scope-tomato/photo.jpg"
        name.parent.mkdir(parents=True, exist_ok=True)
        name.write_bytes(image_bytes())
        self.child.icon.name = "categories/scope-tomato/photo.jpg"
        self.child.save(update_fields=["icon"])

        response = self.client.get(reverse("category_index"))

        self.assertContains(
            response, 'src="/media/categories/scope-tomato/photo.jpg"'
        )


class RestoreCategoryPhotosCommandTests(TestCase):
    """A database that never fetched the photographs can get them back."""

    def setUp(self):
        self.media_root = tempfile.mkdtemp()
        self.media_override = override_settings(MEDIA_ROOT=self.media_root)
        self.media_override.enable()
        self.addCleanup(self.media_override.disable)
        self.addCleanup(shutil.rmtree, self.media_root, ignore_errors=True)

        credits_dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, credits_dir, ignore_errors=True)
        self.credits_path = Path(credits_dir) / "category_photo_credits.json"
        patcher = mock.patch.object(
            fetch_category_photos, "CREDITS_PATH", self.credits_path
        )
        patcher.start()
        self.addCleanup(patcher.stop)

        self.category = Category.objects.create(name="Restore Produce")

    def record(self, stored):
        self.credits_path.write_text(
            json.dumps(
                {
                    self.category.slug: {
                        "file": "Restore.jpg",
                        "licence": "CC BY-SA 3.0",
                        "stored": stored,
                    }
                }
            )
        )

    def store_file(self, name):
        path = Path(self.media_root) / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(image_bytes())
        return name

    def test_command_restores_the_recorded_object_name(self):
        name = self.store_file(f"categories/{self.category.slug}/photo.jpg")
        self.record(name)

        output = StringIO()
        call_command("restore_category_photos", stdout=output, stderr=StringIO())

        self.category.refresh_from_db()
        self.assertEqual(self.category.icon.name, name)
        self.assertIn("1 restored", output.getvalue())

    def test_dry_run_reports_without_writing(self):
        name = self.store_file(f"categories/{self.category.slug}/photo.jpg")
        self.record(name)

        output = StringIO()
        call_command("restore_category_photos", "--dry-run", stdout=output, stderr=StringIO())

        self.category.refresh_from_db()
        self.assertEqual(self.category.icon.name, "")
        self.assertIn("would restore", output.getvalue())

    def test_a_subcategory_is_restored_too(self):
        child = Category.objects.create(name="Restore Child", parent=self.category)
        name = self.store_file(f"categories/{child.slug}/photo.jpg")
        self.credits_path.write_text(
            json.dumps(
                {
                    child.slug: {
                        "file": "Restore.jpg",
                        "licence": "CC BY-SA 3.0",
                        "stored": name,
                    }
                }
            )
        )

        call_command(
            "restore_category_photos", stdout=StringIO(), stderr=StringIO()
        )

        child.refresh_from_db()
        self.assertEqual(child.icon.name, name)

    def test_a_missing_object_is_reported_rather_than_stored(self):
        self.record(f"categories/{self.category.slug}/gone.jpg")

        stderr = StringIO()
        call_command(
            "restore_category_photos", stdout=StringIO(), stderr=stderr
        )

        self.category.refresh_from_db()
        self.assertEqual(self.category.icon.name, "")
        self.assertIn("is not in storage", stderr.getvalue())

    def test_a_category_with_a_photograph_is_left_alone(self):
        kept = self.store_file("categories/kept/kept.jpg")
        self.category.icon.name = kept
        self.category.save(update_fields=["icon"])
        self.record("categories/other/other.jpg")

        call_command("restore_category_photos", stdout=StringIO(), stderr=StringIO())

        self.category.refresh_from_db()
        self.assertEqual(self.category.icon.name, kept)

    def test_the_category_index_draws_the_restored_photograph(self):
        name = self.store_file(f"categories/{self.category.slug}/photo.jpg")
        self.record(name)
        call_command("restore_category_photos", stdout=StringIO(), stderr=StringIO())

        response = self.client.get(reverse("category_index"))

        self.assertContains(response, f'src="{settings.MEDIA_URL}{name}"')


class DeleteDemoListingsCommandTests(TestCase):
    """Demo data must be removable without touching real listings."""

    def setUp(self):
        self.media_root = tempfile.mkdtemp()
        self.media_override = override_settings(MEDIA_ROOT=self.media_root)
        self.media_override.enable()
        self.addCleanup(self.media_override.disable)
        self.addCleanup(shutil.rmtree, self.media_root, ignore_errors=True)
        self.category = Category.objects.create(name="Demo Produce")

        self.demo_farmer = User.objects.create_user(
            "demo-farmer",
            email="demo-farmer@example.com",
            password="temporary-pass-1",
        )
        self.demo_listing = self.make_listing(self.demo_farmer, "Demo tomatoes")

        self.real_farmer = create_farmer("real-farmer")
        self.real_listing = self.make_listing(self.real_farmer, "Real tomatoes")

    def make_listing(self, farmer, title):
        return Listing.objects.create(
            available_on="2026-12-01",
            farmer=farmer,
            category=self.category,
            title=title,
            description="Fixture listing.",
            price=Decimal("10.00"),
        )

    def test_dry_run_reports_without_deleting(self):
        output = StringIO()

        call_command("delete_demo_listings", "--dry-run", stdout=output)

        self.assertIn("Would delete", output.getvalue())
        self.assertIn("1 listing(s)", output.getvalue())
        self.assertTrue(Listing.objects.filter(pk=self.demo_listing.pk).exists())
        self.assertTrue(User.objects.filter(pk=self.demo_farmer.pk).exists())

    def test_command_deletes_demo_data_and_keeps_real_listings(self):
        output = StringIO()

        call_command("delete_demo_listings", stdout=output)

        self.assertIn("Deleted", output.getvalue())
        self.assertFalse(Listing.objects.filter(pk=self.demo_listing.pk).exists())
        self.assertFalse(User.objects.filter(pk=self.demo_farmer.pk).exists())
        self.assertTrue(Listing.objects.filter(pk=self.real_listing.pk).exists())
        self.assertTrue(User.objects.filter(pk=self.real_farmer.pk).exists())

    def test_command_removes_photos_from_storage(self):
        listing = self.make_listing(self.demo_farmer, "Demo with photo")
        photo = ListingImage.objects.create(
            listing=listing,
            image=SimpleUploadedFile(
                "demo.png",
                image_bytes(),
                content_type="image/png",
            ),
        )
        storage = photo.image.storage
        name = photo.image.name

        with self.captureOnCommitCallbacks(execute=True):
            call_command("delete_demo_listings", stdout=StringIO())

        self.assertFalse(ListingImage.objects.filter(pk=photo.pk).exists())
        self.assertFalse(storage.exists(name))

    def test_command_reports_when_there_is_nothing_to_delete(self):
        self.demo_farmer.delete()
        output = StringIO()

        call_command("delete_demo_listings", stdout=output)

        self.assertIn("No demo listings found", output.getvalue())


class FollowBoostTests(TestCase):
    """A follow reorders the signed-in feed and nothing else."""

    def setUp(self):
        from django.contrib.auth import get_user_model
        from django.utils import timezone

        from accounts.models import Follow
        from listings.models import Category, Listing

        self.Follow = Follow
        self.Listing = Listing
        self.now = timezone.now()
        self.followed = create_farmer("followed")
        self.other = create_farmer("other")
        self.buyer = get_user_model().objects.create_user(
            "feedbuyer",
            email="feedbuyer@example.com",
            password="temporary-pass-1",
        )
        category, _ = Category.objects.get_or_create(name="Tomato")
        self.older = self._listing(
            self.followed, "Followed older", category, self.now - timedelta(days=1)
        )
        self.newer = self._listing(
            self.other, "Other newer", category, self.now
        )

    def _listing(self, farmer, title, category, created_at):
        listing = self.Listing.objects.create(
            available_on="2026-12-01",
            farmer=farmer,
            category=category,
            title=title,
            description="Sun-ripened tomatoes.",
            price=Decimal("10.00"),
            stock_quantity=5,
            status=self.Listing.Status.ACTIVE,
        )
        # auto_now_add ignores a passed value, so pin the timestamp after.
        self.Listing.objects.filter(pk=listing.pk).update(
            created_at=created_at
        )
        return listing

    def test_a_followed_farmer_comes_first(self):
        self.Follow.objects.create(follower=self.buyer, farmer=self.followed)
        self.client.force_login(self.buyer)

        body = self.client.get(reverse("listings")).content

        self.assertLess(body.index(b"Followed older"), body.index(b"Other newer"))

    def test_anonymous_visitors_keep_the_newest_first_order(self):
        body = self.client.get(reverse("listings")).content

        self.assertLess(body.index(b"Other newer"), body.index(b"Followed older"))


class ExpireListingsCommandTests(TestCase):
    """The daily sweep that takes idle listings off the market."""

    def setUp(self):
        self.farmer = create_farmer("expiry-farmer")
        self.buyer = User.objects.create_user(
            "expiry-buyer",
            email="expiry-buyer@example.com",
            password="temporary-pass-1",
        )
        self.category = Category.objects.create(name="Expiry Produce")

    def make_listing(self, title, **overrides):
        data = {
            "farmer": self.farmer,
            "category": self.category,
            "title": title,
            "description": "Fresh from the farm.",
            "price": Decimal("100.00"),
            "stock_quantity": Decimal("10"),
            "available_on": "2026-12-01",
            "meetup_location": "Public market",
        }
        data.update(overrides)
        return Listing.objects.create(**data)

    def age(self, listing, days):
        # auto_now ignores a passed value, so pin the clock after the save.
        Listing.objects.filter(pk=listing.pk).update(
            updated_at=timezone.now() - timedelta(days=days)
        )

    def open_deal(self, listing, status=Offer.Status.PENDING):
        conversation = Conversation.objects.create(
            listing=listing,
            buyer=self.buyer,
            farmer=self.farmer,
            listing_title=listing.title,
        )
        return Offer.objects.create(
            conversation=conversation,
            buyer=self.buyer,
            unit_price=Decimal("90.00"),
            unit=listing.unit,
            quantity=Decimal("1"),
            status=status,
        )

    def call(self, *args):
        output = StringIO()
        call_command("expire_listings", *args, stdout=output)
        return output.getvalue()

    def test_an_idle_listing_leaves_the_market(self):
        listing = self.make_listing("Idle tomatoes")
        self.age(listing, settings.LISTING_EXPIRY_DAYS + 1)

        output = self.call()

        listing.refresh_from_db()
        self.assertEqual(listing.status, Listing.Status.EXPIRED)
        self.assertIn("1 listing(s) expired", output)
        self.assertNotContains(
            self.client.get(reverse("listings")), listing.title
        )

    def test_a_sold_out_listing_also_expires(self):
        listing = self.make_listing(
            "Idle sold out squash",
            status=Listing.Status.SOLD_OUT,
            status_note="Back next week.",
        )
        self.age(listing, settings.LISTING_EXPIRY_DAYS + 1)

        self.call()

        listing.refresh_from_db()
        self.assertEqual(listing.status, Listing.Status.EXPIRED)
        self.assertIsNone(listing.sold_out_at)
        self.assertEqual(listing.status_note, "")

    def test_a_fresh_listing_is_left_alone(self):
        listing = self.make_listing("Fresh okra")
        self.age(listing, settings.LISTING_EXPIRY_DAYS - 1)

        self.call()

        listing.refresh_from_db()
        self.assertEqual(listing.status, Listing.Status.ACTIVE)

    def test_drafts_and_archived_listings_are_left_alone(self):
        draft = self.make_listing(
            "Idle draft", status=Listing.Status.DRAFT
        )
        archived = self.make_listing(
            "Idle archived", status=Listing.Status.ARCHIVED
        )
        self.age(draft, settings.LISTING_EXPIRY_DAYS + 30)
        self.age(archived, settings.LISTING_EXPIRY_DAYS + 30)

        self.call()

        draft.refresh_from_db()
        archived.refresh_from_db()
        self.assertEqual(draft.status, Listing.Status.DRAFT)
        self.assertEqual(archived.status, Listing.Status.ARCHIVED)

    def test_a_pending_offer_keeps_the_listing(self):
        listing = self.make_listing("Negotiating tomatoes")
        self.open_deal(listing)
        self.age(listing, settings.LISTING_EXPIRY_DAYS + 1)

        self.call()

        listing.refresh_from_db()
        self.assertEqual(listing.status, Listing.Status.ACTIVE)

    def test_an_accepted_offer_keeps_the_listing(self):
        listing = self.make_listing("Sold by offer")
        self.open_deal(listing, status=Offer.Status.ACCEPTED)
        self.age(listing, settings.LISTING_EXPIRY_DAYS + 1)

        self.call()

        listing.refresh_from_db()
        self.assertEqual(listing.status, Listing.Status.ACTIVE)

    def test_the_listing_expires_once_its_deal_is_settled(self):
        listing = self.make_listing("Settled tomatoes")
        offer = self.open_deal(listing)
        self.age(listing, settings.LISTING_EXPIRY_DAYS + 1)
        offer.status = Offer.Status.DECLINED
        offer.save(update_fields=["status"])

        self.call()

        listing.refresh_from_db()
        self.assertEqual(listing.status, Listing.Status.EXPIRED)

    def test_a_dry_run_writes_nothing(self):
        listing = self.make_listing("Idle eggplant")
        self.age(listing, settings.LISTING_EXPIRY_DAYS + 1)

        output = self.call("--dry-run")

        listing.refresh_from_db()
        self.assertEqual(listing.status, Listing.Status.ACTIVE)
        self.assertIn("1 listing(s) would expire", output)

    def test_a_second_run_writes_nothing(self):
        listing = self.make_listing("Idle cabbage")
        self.age(listing, settings.LISTING_EXPIRY_DAYS + 1)
        self.call()

        output = self.call()

        listing.refresh_from_db()
        self.assertEqual(listing.status, Listing.Status.EXPIRED)
        self.assertIn("0 listing(s) expired", output)

    def test_a_listing_near_expiry_queues_a_reminder(self):
        listing = self.make_listing("Nearly idle lettuce")
        self.age(listing, settings.LISTING_EXPIRY_DAYS - 1)

        output = self.call()

        listing.refresh_from_db()
        self.assertEqual(listing.status, Listing.Status.ACTIVE)
        self.assertTrue(
            Notification.objects.filter(
                listing=listing,
                kind=Notification.Kind.LISTING_EXPIRY,
            ).exists()
        )
        self.assertIn("1 reminder(s) sent", output)
        self.assertIn("0 listing(s) expired", output)

    def test_a_dry_run_sends_no_reminder(self):
        listing = self.make_listing("Nearly idle chard")
        self.age(listing, settings.LISTING_EXPIRY_DAYS - 1)

        output = self.call("--dry-run")

        self.assertFalse(
            Notification.objects.filter(
                kind=Notification.Kind.LISTING_EXPIRY
            ).exists()
        )
        self.assertIn("1 reminder(s) would go out", output)

    def test_the_expiry_run_sends_no_late_reminder(self):
        listing = self.make_listing("Overdue chard")
        self.age(listing, settings.LISTING_EXPIRY_DAYS + 1)

        self.call()

        listing.refresh_from_db()
        self.assertEqual(listing.status, Listing.Status.EXPIRED)
        self.assertFalse(
            Notification.objects.filter(
                kind=Notification.Kind.LISTING_EXPIRY
            ).exists()
        )

    def test_the_days_option_overrides_the_window(self):
        listing = self.make_listing("Ten day old beans")
        self.age(listing, 10)

        self.call("--days", "5")

        listing.refresh_from_db()
        self.assertEqual(listing.status, Listing.Status.EXPIRED)

    def test_a_negative_window_is_refused(self):
        with self.assertRaises(CommandError):
            self.call("--days", "-1")


class MultipleBatchesTests(TestCase):
    """Several batches of one commodity may be on the market at once."""

    def setUp(self):
        self.farmer = create_farmer("batches-farmer")
        self.category = Category.objects.create(name="Batches Produce")

    def make_listing(self, title):
        return Listing.objects.create(
            available_on="2026-12-01",
            farmer=self.farmer,
            category=self.category,
            title=title,
            description="A separate harvest.",
            price=Decimal("50.00"),
            stock_quantity=Decimal("5"),
            meetup_location="Public market",
        )

    def test_a_farmer_can_hold_two_batches_of_one_produce(self):
        first = self.make_listing("Morning harvest")
        second = self.make_listing("Afternoon harvest")

        self.assertEqual(first.category, second.category)
        self.assertEqual(
            Listing.objects.filter(
                farmer=self.farmer,
                category=self.category,
                status=Listing.Status.ACTIVE,
            ).count(),
            2,
        )

    def test_each_batch_keeps_its_own_stock_and_price(self):
        first = self.make_listing("Morning harvest")
        second = self.make_listing("Afternoon harvest")
        Listing.objects.filter(pk=second.pk).update(
            stock_quantity=Decimal("2"),
            price=Decimal("40.00"),
        )
        second.refresh_from_db()

        self.assertNotEqual(
            (first.stock_quantity, first.price),
            (second.stock_quantity, second.price),
        )

    def test_the_open_cap_counts_every_batch(self):
        for index in range(Listing.MAX_OPEN_LISTINGS):
            self.make_listing(f"Batch {index}")

        self.client.force_login(self.farmer)
        response = self.client.get(reverse("listing_create"))

        self.assertRedirects(response, reverse("my_listings"))


class SavedSearchTests(TestCase):
    def setUp(self):
        self.farmer = User.objects.create_user(
            "saved-search-farmer",
            email="saved-search-farmer@example.com",
            password="temporary-pass-1",
        )
        self.farmer.profile.role = Profile.Role.FARMER
        self.farmer.profile.save(update_fields=["role"])
        self.buyer = User.objects.create_user(
            "saved-search-buyer",
            email="saved-search-buyer@example.com",
            password="temporary-pass-1",
        )
        self.category, _ = Category.objects.get_or_create(name="Tomato")
        self.listing = Listing.objects.create(
            available_on="2026-12-01",
            farmer=self.farmer,
            category=self.category,
            title="Fresh tomatoes",
            description="Picked this morning.",
            price=Decimal("120.00"),
            unit=Listing.Unit.KILOGRAM,
            stock_quantity=Decimal("25"),
            status=Listing.Status.ACTIVE,
            meetup_location="Quezon City",
        )

    def make_search(self, user=None, **overrides):
        values = {"user": user or self.buyer}
        values.update(overrides)
        return SavedSearch.objects.create(**values)

    def test_matches_the_saved_words(self):
        self.assertTrue(
            self.make_search(query="fresh tomato").matches(self.listing)
        )
        self.assertFalse(self.make_search(query="mango").matches(self.listing))

    def test_matches_category_condition_and_location(self):
        search = self.make_search(
            category=self.category,
            condition=Listing.Condition.FRESH,
            location="Quezon",
        )

        self.assertTrue(search.matches(self.listing))
        self.assertFalse(
            self.make_search(condition=Listing.Condition.RIPE).matches(
                self.listing
            )
        )
        self.assertFalse(
            self.make_search(location="Cebu").matches(self.listing)
        )

    def test_matches_pricing_and_price_range(self):
        self.assertTrue(
            self.make_search(pricing=SavedSearch.Pricing.PAID).matches(
                self.listing
            )
        )
        self.assertFalse(
            self.make_search(pricing=SavedSearch.Pricing.FREE).matches(
                self.listing
            )
        )
        self.assertTrue(self.make_search(min_price="100").matches(self.listing))
        self.assertFalse(
            self.make_search(min_price="200").matches(self.listing)
        )
        self.assertTrue(self.make_search(max_price="150").matches(self.listing))

        free = Listing.objects.create(
            available_on="2026-12-01",
            farmer=self.farmer,
            category=self.category,
            title="Free tomatoes",
            description="Take them.",
            is_free=True,
            price=None,
            unit=Listing.Unit.KILOGRAM,
            stock_quantity=Decimal("2"),
            status=Listing.Status.ACTIVE,
        )
        self.assertTrue(
            self.make_search(pricing=SavedSearch.Pricing.FREE).matches(free)
        )
        # A price range never matches a free listing, whose price is NULL.
        self.assertFalse(self.make_search(max_price="150").matches(free))

    def test_label_and_criteria_describe_the_filters(self):
        search = self.make_search(
            category=self.category,
            condition=Listing.Condition.FRESH,
            location="Quezon City",
            max_price=Decimal("150.00"),
        )

        self.assertEqual(search.label, "Tomato")
        self.assertEqual(
            search.criteria,
            ["Tomato", "Fresh Harvest", "Quezon City", "up to ₱150.00"],
        )
        self.assertEqual(self.make_search(query="tomato").label, "tomato")

    def test_form_needs_at_least_one_filter(self):
        form = SavedSearchForm(data={})

        self.assertFalse(form.is_valid())
        self.assertIn("Choose at least one filter to save.", form.non_field_errors())

    def test_form_rejects_a_reversed_price_range(self):
        form = SavedSearchForm(
            data={"min_price": "200.00", "max_price": "100.00"}
        )

        self.assertFalse(form.is_valid())
        self.assertIn("max_price", form.errors)

    def test_saving_a_search_from_the_page(self):
        self.client.force_login(self.buyer)

        response = self.client.post(
            reverse("saved_search_create"),
            {"query": "tomato", "location": "Quezon City"},
            follow=True,
        )

        self.assertEqual(response.redirect_chain, [(reverse("saved_searches"), 302)])
        self.assertContains(response, "Search saved.")
        saved = SavedSearch.objects.get(user=self.buyer)
        self.assertEqual(saved.query, "tomato")
        self.assertEqual(saved.location, "Quezon City")

    def test_saving_the_same_search_twice_keeps_one(self):
        self.client.force_login(self.buyer)
        self.client.post(reverse("saved_search_create"), {"query": "tomato"})

        response = self.client.post(
            reverse("saved_search_create"),
            {"query": "tomato"},
            follow=True,
        )

        self.assertContains(response, "already saved")
        self.assertEqual(SavedSearch.objects.filter(user=self.buyer).count(), 1)

    def test_saved_searches_page_lists_only_yours(self):
        other = User.objects.create_user(
            "other-saver",
            email="other-saver@example.com",
            password="temporary-pass-1",
        )
        self.make_search(query="mine")
        self.make_search(user=other, query="theirs")
        self.client.force_login(self.buyer)

        response = self.client.get(reverse("saved_searches"))

        self.assertContains(response, "mine")
        self.assertNotContains(response, "theirs")

    def test_the_category_field_is_the_searchable_picker(self):
        self.client.force_login(self.buyer)

        response = self.client.get(reverse("saved_searches"))

        self.assertContains(response, 'data-category-picker')
        self.assertContains(response, 'id="saved-category-trigger"')
        self.assertContains(response, 'id="id_category"')

    def test_removing_a_saved_search(self):
        saved = self.make_search(query="tomato")
        self.client.force_login(self.buyer)

        self.client.post(reverse("saved_search_delete", args=[saved.pk]))

        self.assertFalse(SavedSearch.objects.filter(pk=saved.pk).exists())

    def test_removing_someone_elses_search_is_a_404(self):
        saved = self.make_search(query="tomato")
        self.client.force_login(self.farmer)

        response = self.client.post(
            reverse("saved_search_delete", args=[saved.pk])
        )

        self.assertEqual(response.status_code, 404)
        self.assertTrue(SavedSearch.objects.filter(pk=saved.pk).exists())

    def test_the_cap_refuses_another_search(self):
        for index in range(SavedSearch.MAX_PER_USER):
            self.make_search(query=f"tomato-{index}")
        self.client.force_login(self.buyer)

        response = self.client.post(
            reverse("saved_search_create"),
            {"query": "one-more"},
            follow=True,
        )

        self.assertContains(response, "at most")
        self.assertEqual(
            SavedSearch.objects.filter(user=self.buyer).count(),
            SavedSearch.MAX_PER_USER,
        )

    def test_the_page_is_paginated(self):
        for index in range(25):
            self.make_search(query=f"tomato-{index}")
        self.client.force_login(self.buyer)

        response = self.client.get(reverse("saved_searches"))

        self.assertEqual(len(response.context["saved_searches"]), 24)
        self.assertEqual(response.context["page_obj"].paginator.count, 25)

    def test_browse_offers_the_save_button_only_with_filters(self):
        self.client.force_login(self.buyer)

        plain = self.client.get(reverse("listings"))
        filtered = self.client.get(reverse("listings"), {"q": "tomato"})

        self.assertNotContains(plain, "Save this search")
        self.assertContains(filtered, "Save this search")
        self.assertContains(filtered, 'name="query" value="tomato"')

    def test_a_new_matching_listing_notifies_the_buyer(self):
        saved = self.make_search(query="tomato")

        created = notify_saved_search_matches(self.listing.pk)

        self.assertEqual(len(created), 1)
        notification = Notification.objects.get()
        self.assertEqual(notification.recipient, self.buyer)
        self.assertEqual(notification.kind, Notification.Kind.SAVED_SEARCH)
        self.assertEqual(notification.saved_search, saved)
        self.assertEqual(notification.listing, self.listing)
        self.assertEqual(
            notification.url,
            reverse("listing_detail", args=[self.listing.public_id]),
        )
        self.assertIn("tomato", notification.title)
        self.assertIn(self.listing.title, notification.body)
        self.assertEqual(
            NotificationDelivery.objects.get().dedupe_key,
            f"saved-search:{saved.pk}:{self.listing.pk}",
        )

    def test_a_listing_that_does_not_match_notifies_nobody(self):
        self.make_search(query="mango")

        self.assertEqual(notify_saved_search_matches(self.listing.pk), [])
        self.assertFalse(Notification.objects.exists())

    def test_the_farmer_who_listed_it_is_not_notified(self):
        self.make_search(user=self.farmer, query="tomato")

        self.assertEqual(notify_saved_search_matches(self.listing.pk), [])
        self.assertFalse(Notification.objects.exists())

    def test_a_second_run_does_not_repeat(self):
        self.make_search(query="tomato")
        notify_saved_search_matches(self.listing.pk)

        self.assertEqual(notify_saved_search_matches(self.listing.pk), [])
        self.assertEqual(Notification.objects.count(), 1)

    def test_an_inactive_buyer_is_skipped(self):
        saved = self.make_search(query="tomato")
        User.objects.filter(pk=self.buyer.pk).update(is_active=False)

        self.assertEqual(notify_saved_search_matches(self.listing.pk), [])
        self.assertFalse(
            Notification.objects.filter(recipient_id=saved.user_id).exists()
        )

    def test_the_match_email_uses_its_template(self):
        self.make_search(query="tomato")
        notify_saved_search_matches(self.listing.pk)

        call_command("send_notification_emails", stdout=StringIO())

        email = mail.outbox[0]
        self.assertEqual(email.to, [self.buyer.email])
        self.assertIn("has a new match", email.subject)
        self.assertIn("View the listing", email.body)
        self.assertIn("saved a search", email.body)

    def test_creating_a_listing_through_the_view_notifies(self):
        self.make_search(query="tomato")
        self.client.force_login(self.farmer)

        self.client.post(
            reverse("listing_create"),
            {
                "title": "Fresh tomatoes",
                "category": self.category.pk,
                "condition": Listing.Condition.FRESH,
                "description": "Picked this morning.",
                "price": "120.00",
                "unit": Listing.Unit.KILOGRAM,
                "stock_quantity": "25",
                "status": Listing.Status.ACTIVE,
                "available_on": "2026-12-01",
                "meetup_location": "Quezon City",
                "images": uploaded_image("cover.png"),
            },
        )

        self.assertTrue(
            Notification.objects.filter(
                recipient=self.buyer,
                kind=Notification.Kind.SAVED_SEARCH,
            ).exists()
        )

    def test_restoring_a_sold_out_listing_notifies(self):
        self.make_search(query="tomato")
        Listing.objects.filter(pk=self.listing.pk).mark_sold_out()
        self.client.force_login(self.farmer)

        self.client.post(
            reverse("listing_status", args=[self.listing.public_id]),
            {"stock_quantity": "5"},
        )

        self.assertTrue(
            Notification.objects.filter(
                recipient=self.buyer,
                kind=Notification.Kind.SAVED_SEARCH,
            ).exists()
        )


class LandingPageTests(TestCase):
    """The Figma landing page: sort tabs, counts and the saved-search panel."""

    def setUp(self):
        self.farmer = User.objects.create_user(
            "landing-farmer",
            email="landing-farmer@example.com",
            password="temporary-pass-1",
        )
        self.farmer.profile.role = Profile.Role.FARMER
        self.farmer.profile.save(update_fields=["role"])
        self.other_farmer = User.objects.create_user(
            "landing-other",
            email="landing-other@example.com",
            password="temporary-pass-1",
        )
        self.other_farmer.profile.role = Profile.Role.FARMER
        self.other_farmer.profile.save(update_fields=["role"])
        self.buyer = User.objects.create_user(
            "landing-buyer",
            email="landing-buyer@example.com",
            password="temporary-pass-1",
        )
        self.category, _ = Category.objects.get_or_create(name="Landing Okra")
        self.cheap = self.make_listing("Cheap okra", "10.00")
        self.dear = self.make_listing("Dear okra", "90.00")
        self.free = self.make_listing("Free okra", None, is_free=True)
        self.unfollowed = self.make_listing(
            "Other okra",
            "50.00",
            farmer=self.other_farmer,
        )

    def make_listing(self, title, price, is_free=False, **overrides):
        values = {
            "farmer": self.farmer,
            "category": self.category,
            "title": title,
            "description": "Picked this morning.",
            "price": None if price is None else Decimal(price),
            "is_free": is_free,
            "stock_quantity": Decimal("20"),
            "status": Listing.Status.ACTIVE,
            "available_on": "2026-12-01",
            "meetup_location": "Lucena City",
        }
        values.update(overrides)
        return Listing.objects.create(**values)

    def test_lowest_price_puts_the_cheapest_first_and_free_last(self):
        response = self.client.get(reverse("listings"), {"sort": "price"})

        listings = list(response.context["page_obj"].object_list)

        self.assertEqual(response.context["selected_sort"], "price")
        self.assertEqual(listings[0].pk, self.cheap.pk)
        self.assertEqual(listings[-1].pk, self.free.pk)

    def test_free_first_puts_the_free_listing_on_top(self):
        response = self.client.get(reverse("listings"), {"sort": "free"})

        self.assertEqual(response.context["listings"][0].pk, self.free.pk)

    def test_followed_farmers_is_hidden_and_ignored_without_an_account(self):
        response = self.client.get(reverse("listings"), {"sort": "following"})

        self.assertEqual(response.context["selected_sort"], "newest")
        self.assertNotContains(response, "Followed farmers")

    def test_followed_farmers_narrows_to_the_people_you_follow(self):
        Follow.objects.create(follower=self.buyer, farmer=self.farmer)
        self.client.force_login(self.buyer)

        response = self.client.get(reverse("listings"), {"sort": "following"})

        self.assertEqual(response.context["page_obj"].paginator.count, 3)
        self.assertContains(response, "Followed farmers")

    def test_an_unknown_sort_falls_back_to_newest(self):
        response = self.client.get(reverse("listings"), {"sort": "sideways"})

        self.assertEqual(response.context["selected_sort"], "newest")

    def test_the_category_strip_links_to_every_category(self):
        response = self.client.get(reverse("listings"))

        self.assertContains(response, "Show all")
        self.assertContains(
            response,
            f'href="{reverse("category_index")}"',
        )

    def test_the_banner_counts_the_whole_market_not_the_search(self):
        response = self.client.get(reverse("listings"), {"q": "cheap"})

        self.assertEqual(
            response.context["stats"]["listings"],
            Listing.objects.public().count(),
        )
        self.assertEqual(response.context["stats"]["farmers"], 2)
        self.assertContains(response, "Fresh produce from local farms")

    def test_the_search_panel_lists_the_visitors_saved_searches(self):
        SavedSearch.objects.create(user=self.buyer, query="okra")
        self.client.force_login(self.buyer)

        response = self.client.get(reverse("listings"))

        chips = response.context["saved_search_chips"]
        self.assertEqual(len(chips), 1)
        self.assertEqual(chips[0]["label"], "okra")
        self.assertEqual(chips[0]["count"], 4)
        self.assertContains(response, 'id="search-panel"')

    def test_a_visitor_without_saved_searches_gets_no_panel(self):
        response = self.client.get(reverse("listings"))

        self.assertEqual(response.context["saved_search_chips"], [])
        self.assertNotContains(response, 'id="search-panel"')


class PerformanceBudgetTests(TestCase):
    """The SRS budgets: 10 s for the reference price, 3 s per action.

    These are single-request bounds on a seeded catalogue, not a 500-user load
    test; the query counts keep a page from growing with the number of rows.
    """

    def setUp(self):
        self.farmer = User.objects.create_user(
            "perf-farmer",
            email="perf-farmer@example.com",
            password="temporary-pass-1",
        )
        self.farmer.profile.role = Profile.Role.FARMER
        self.farmer.profile.save(update_fields=["role"])
        self.category, _ = Category.objects.get_or_create(name="Tomato")
        Listing.objects.bulk_create(
            [
                Listing(
                    farmer=self.farmer,
                    category=self.category,
                    title=f"Tomato batch {index}",
                    description="Fresh tomatoes from the farm.",
                    price=Decimal("100.00"),
                    unit=Listing.Unit.KILOGRAM,
                    stock_quantity=Decimal("25"),
                    status=Listing.Status.ACTIVE,
                    available_on="2026-12-01",
                    meetup_location="Quezon City",
                )
                for index in range(300)
            ]
        )
        self.listings = list(
            Listing.objects.filter(farmer=self.farmer).order_by("pk")
        )
        snapshot()

    def test_browse_search_and_filter_budget(self):
        start = time.perf_counter()
        with CaptureQueriesContext(connection) as queries:
            response = self.client.get(
                reverse("listings"),
                {
                    "q": "tomato",
                    "pricing": "paid",
                    "condition": Listing.Condition.FRESH,
                    "min_price": "50",
                    "max_price": "150",
                },
            )
        elapsed = time.perf_counter() - start

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["page_obj"].paginator.count, 300)
        self.assertLessEqual(len(queries), 12)
        self.assertLess(elapsed, 3)

    def test_listing_detail_with_a_reference_price_budget(self):
        listing = self.listings[0]

        start = time.perf_counter()
        with CaptureQueriesContext(connection) as queries:
            response = self.client.get(
                reverse("listing_detail", args=[listing.public_id])
            )
        elapsed = time.perf_counter() - start

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Market reference")
        self.assertLessEqual(len(queries), 20)
        self.assertLess(elapsed, 10)

    def test_price_history_budget(self):
        start = time.perf_counter()
        with CaptureQueriesContext(connection) as queries:
            response = self.client.get(
                reverse("reference_history"),
                {
                    "category": self.category.slug,
                    "unit": Listing.Unit.KILOGRAM,
                },
            )
        elapsed = time.perf_counter() - start

        self.assertEqual(response.status_code, 200)
        self.assertLessEqual(len(queries), 12)
        self.assertLess(elapsed, 3)


class BrowseFilterSheetTests(TestCase):
    """The filter sheet: its price card, its filter count and its live total."""

    def setUp(self):
        self.farmer = create_farmer("sheet-farmer")
        self.category, _ = Category.objects.get_or_create(name="Tomato")

    def a_listing(self, price, title=None):
        return Listing.objects.create(
            farmer=self.farmer,
            category=self.category,
            title=title or f"Tomato at {price}",
            description="Fresh tomatoes from the farm.",
            price=Decimal(price),
            unit=Listing.Unit.KILOGRAM,
            stock_quantity=Decimal("10"),
            status=Listing.Status.ACTIVE,
            available_on="2026-12-01",
            meetup_location="Lucena City, Quezon",
        )

    def test_price_ends_cover_every_priced_match(self):
        self.a_listing("10.00")
        self.a_listing("50.00")
        self.a_listing("120.00")

        bounds = self.client.get(reverse("listings")).context["price_bounds"]

        self.assertLessEqual(bounds["low"], Decimal("10"))
        self.assertGreaterEqual(bounds["high"], Decimal("120"))
        self.assertGreaterEqual(bounds["step"], Decimal("1"))
        self.assertEqual(bounds["step"] * 20, bounds["high"] - bounds["low"])

    def test_scale_labels_run_from_the_low_end_to_the_high_end(self):
        self.a_listing("10.00")
        self.a_listing("50.00")
        self.a_listing("120.00")

        response = self.client.get(reverse("listings"), {"min_price": "100"})

        page = response.context
        scale = page["price_scale"]
        # Five labels, the ends of the card, measured before the band applies.
        self.assertEqual(len(scale), 5)
        self.assertEqual(scale[0], page["price_bounds"]["low"])
        self.assertEqual(scale[-1], page["price_bounds"]["high"])
        self.assertEqual(sorted(scale), scale)
        # The low end sits on the step below the cheapest asking price.
        self.assertLessEqual(page["price_bounds"]["low"], Decimal("10"))

    def test_a_free_listing_is_outside_the_price_card(self):
        Listing.objects.create(
            farmer=self.farmer,
            category=self.category,
            title="Free tomato crate",
            description="Pick up today.",
            is_free=True,
            unit=Listing.Unit.KILOGRAM,
            stock_quantity=Decimal("4"),
            status=Listing.Status.ACTIVE,
            available_on="2026-12-01",
            meetup_location="Lucena City, Quezon",
        )

        response = self.client.get(reverse("listings"))

        self.assertIsNone(response.context["price_bounds"])
        self.assertEqual(response.context["price_scale"], [])

    def test_filter_count_ignores_the_search_text(self):
        self.a_listing("10.00")

        page = self.client.get(reverse("listings"), {"q": "tomato"}).context
        self.assertEqual(page["filter_count"], 0)

        page = self.client.get(
            reverse("listings"),
            {
                "q": "tomato",
                "category": self.category.slug,
                "condition": Listing.Condition.FRESH,
                "pricing": "paid",
                "location": "Lucena",
                "min_price": "5",
            },
        ).context
        self.assertEqual(page["filter_count"], 5)

    def test_results_carry_the_true_total(self):
        for index in range(30):
            self.a_listing("10.00", title=f"Tomato batch {index}")

        response = self.client.get(
            reverse("listings"), headers={"x-listings-fragment": "1"}
        )

        self.assertEqual(response.context["page_obj"].paginator.count, 30)
        self.assertContains(
            response, '<span data-result-count class="hidden">30</span>', html=False
        )

    def test_the_sheet_renders_its_rows(self):
        self.a_listing("40.00")

        response = self.client.get(reverse("listings"))

        self.assertContains(response, 'class="filter-sheet"')
        self.assertContains(response, 'data-row-value="category"')
        self.assertContains(response, "data-clear-filters")
        self.assertContains(response, "data-location-list")
        self.assertContains(response, "data-price-card")
        self.assertContains(response, "data-chip-min")
        self.assertContains(response, "data-price-bar")


class PublicLocationSuggestionTests(TestCase):
    """The browse filter's place row reaches the PSGC lookup signed out."""

    def setUp(self):
        from django.core.cache import cache

        cache.clear()
        PhilippinePlace.objects.create(
            psgc_code="045624000",
            level=PhilippinePlace.Level.MUNICIPALITY,
            name="Lucena City",
            province_name="Quezon",
            region_name="CALABARZON",
        )

    def test_an_anonymous_visitor_gets_places(self):
        response = self.client.get(
            reverse("location_suggestions"), {"q": "lucena"}
        )

        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(payload["suggestions"][0]["name"], "Lucena City")

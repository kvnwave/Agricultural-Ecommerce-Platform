import tempfile
from datetime import timedelta
from decimal import Decimal
from io import StringIO
from pathlib import Path

from django.contrib import admin as django_admin
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import IntegrityError
from django.db.models import ProtectedError
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from accounts.models import Profile, User
from listings.models import Category, Listing

from .admin import ReferencePriceAdmin
from .models import ExternalPrice, ReferencePrice
from .services import MIN_SAMPLE, SAMPLE_DAYS, category_medians, snapshot


def make_user(username, role):
    user = User.objects.create_user(
        username=username,
        email=f"{username}@example.com",
        password="temporary-pass-1",
    )
    user.profile.set_role(role)
    return user


def make_farmer(username="price-farmer"):
    return make_user(username, Profile.Role.FARMER)


def make_officer(username="price-officer"):
    return make_user(username, Profile.Role.MARKET_OFFICER)


def make_listing(
    farmer,
    category,
    price=Decimal("100.00"),
    unit=Listing.Unit.KILOGRAM,
    is_free=False,
    status=Listing.Status.ACTIVE,
    age=None,
):
    listing = Listing.objects.create(
        available_on="2026-12-01",
        farmer=farmer,
        category=category,
        title=f"{category.name} listing",
        description="Fresh from the farm.",
        price=None if is_free else price,
        is_free=is_free,
        unit=unit,
        stock_quantity=Decimal("10"),
        meetup_location="Public market",
        status=status,
    )
    if age is not None:
        # created_at is auto_now_add, so an old row is only reachable with an
        # update after the insert.
        Listing.objects.filter(pk=listing.pk).update(
            created_at=timezone.now() - age
        )
    return listing


class SnapshotTests(TestCase):
    def setUp(self):
        self.farmer = make_farmer()
        self.category = Category.objects.create(name="Snapshot Produce")

    def make_sample(self, prices, unit=Listing.Unit.KILOGRAM):
        return [
            make_listing(self.farmer, self.category, price=price, unit=unit)
            for price in prices
        ]

    def test_a_thin_sample_writes_no_row(self):
        self.make_sample([Decimal("10")] * (MIN_SAMPLE - 1))

        written, kept = snapshot()

        self.assertEqual(written, [])
        self.assertEqual(kept, 0)
        self.assertFalse(ReferencePrice.objects.exists())

    def test_the_row_keeps_the_median_and_the_middle_half(self):
        self.make_sample(
            [
                Decimal("100.00"),
                Decimal("120.00"),
                Decimal("140.00"),
                Decimal("160.00"),
                Decimal("200.00"),
            ]
        )

        written, _ = snapshot()

        self.assertEqual(len(written), 1)
        row = ReferencePrice.objects.get()
        self.assertEqual(row.median, Decimal("140.00"))
        self.assertEqual(row.low, Decimal("120.00"))
        self.assertEqual(row.high, Decimal("160.00"))
        self.assertEqual(row.sample_size, 5)

    def test_each_unit_is_its_own_commodity(self):
        self.make_sample([Decimal("100.00")] * MIN_SAMPLE)
        self.make_sample([Decimal("10.00")] * MIN_SAMPLE, unit=Listing.Unit.PIECE)

        snapshot()

        self.assertEqual(ReferencePrice.objects.count(), 2)
        self.assertEqual(
            ReferencePrice.objects.get(unit=Listing.Unit.PIECE).median,
            Decimal("10.00"),
        )

    def test_free_draft_and_archived_listings_are_left_out(self):
        self.make_sample([Decimal("100.00")] * MIN_SAMPLE)
        for index in range(MIN_SAMPLE):
            make_listing(self.farmer, self.category, is_free=True)
            make_listing(
                self.farmer,
                self.category,
                status=Listing.Status.DRAFT,
            )
            make_listing(
                self.farmer,
                self.category,
                status=Listing.Status.ARCHIVED,
            )

        snapshot()

        row = ReferencePrice.objects.get()
        self.assertEqual(row.sample_size, MIN_SAMPLE)
        self.assertEqual(row.median, Decimal("100.00"))

    def test_a_listing_older_than_the_window_is_left_out(self):
        self.make_sample([Decimal("100.00")] * (MIN_SAMPLE - 1))
        make_listing(
            self.farmer,
            self.category,
            price=Decimal("900.00"),
            age=timedelta(days=SAMPLE_DAYS + 1),
        )

        written, _ = snapshot()

        self.assertEqual(written, [])
        self.assertFalse(ReferencePrice.objects.exists())

    def test_the_snapshot_is_written_once_per_day(self):
        self.make_sample([Decimal("100.00")] * MIN_SAMPLE)

        snapshot()
        written, kept = snapshot()

        self.assertEqual(written, [])
        self.assertEqual(kept, 1)
        self.assertEqual(ReferencePrice.objects.count(), 1)

    def test_a_later_snapshot_does_not_rewrite_an_earlier_day(self):
        self.make_sample([Decimal("100.00")] * MIN_SAMPLE)
        snapshot()

        # Prices change after the day closed; the stored row must not move.
        Listing.objects.update(price=Decimal("500.00"))
        snapshot(trading_date=timezone.localdate() + timedelta(days=1))

        row = ReferencePrice.objects.get(
            trading_date=timezone.localdate()
        )
        self.assertEqual(row.median, Decimal("100.00"))

    def test_one_row_per_commodity_day_is_enforced(self):
        self.make_sample([Decimal("100.00")] * MIN_SAMPLE)
        snapshot()
        row = ReferencePrice.objects.get()

        with self.assertRaises(IntegrityError):
            ReferencePrice.objects.create(
                category=self.category,
                unit=row.unit,
                trading_date=row.trading_date,
                sample_size=5,
                median=Decimal("1.00"),
                low=Decimal("1.00"),
                high=Decimal("1.00"),
            )

    def test_category_medians_uses_the_same_rule(self):
        self.make_sample([Decimal("100.00")] * (MIN_SAMPLE - 1))

        self.assertEqual(category_medians(), {})

        self.make_sample([Decimal("200.00")])
        snapshot()

        # The staff monitor and the snapshot must agree on what the median is.
        self.assertEqual(
            category_medians(),
            {"Snapshot Produce": ReferencePrice.objects.get().median},
        )
        self.assertEqual(
            category_medians()["Snapshot Produce"],
            Decimal("100.00"),
        )


class SnapshotCommandTests(TestCase):
    def setUp(self):
        self.farmer = make_farmer("command-farmer")
        self.category = Category.objects.create(name="Command Produce")

    def fill(self, prices=None):
        for price in prices or [Decimal("100.00")] * MIN_SAMPLE:
            make_listing(self.farmer, self.category, price=price)

    def call(self, *args):
        output = StringIO()
        call_command("snapshot_reference_prices", *args, stdout=output)
        return output.getvalue()

    def test_the_command_writes_todays_row(self):
        self.fill()

        output = self.call()

        row = ReferencePrice.objects.get()
        self.assertEqual(row.trading_date, timezone.localdate())
        self.assertIn("1 written", output)

    def test_a_second_run_leaves_the_day_alone(self):
        self.fill()
        self.call()

        output = self.call()

        self.assertEqual(ReferencePrice.objects.count(), 1)
        self.assertIn("0 written", output)
        self.assertIn("1 already there", output)

    def test_date_backfills_another_day_without_touching_today(self):
        self.fill()
        self.call()
        yesterday = timezone.localdate() - timedelta(days=1)

        self.call("--date", yesterday.isoformat())

        self.assertEqual(
            set(ReferencePrice.objects.values_list("trading_date", flat=True)),
            {timezone.localdate(), yesterday},
        )

    def test_a_bad_date_is_refused(self):
        with self.assertRaises(CommandError):
            self.call("--date", "yesterday")

    def test_an_empty_market_writes_nothing(self):
        output = self.call()

        self.assertFalse(ReferencePrice.objects.exists())
        self.assertIn("0 written", output)


class ReferenceLookupTests(TestCase):
    def setUp(self):
        self.farmer = make_farmer("lookup-farmer")
        self.category = Category.objects.create(name="Lookup Produce")

    def make_sample(self, count=MIN_SAMPLE, **overrides):
        for _ in range(count):
            make_listing(self.farmer, self.category, **overrides)

    def lookup(self, **params):
        return self.client.get(reverse("reference_lookup"), params)

    def test_the_panel_shows_the_range_and_the_date(self):
        self.make_sample()
        snapshot()

        response = self.lookup(
            category=self.category.slug,
            unit=Listing.Unit.KILOGRAM,
        )

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "pricing/_reference_panel.html")
        self.assertContains(response, "₱100.00")
        self.assertContains(response, "5 listings")
        self.assertContains(
            response, "Source: active paid listings on this marketplace"
        )
        self.assertContains(response, "recorded ")

    def test_an_unknown_category_asks_for_a_choice(self):
        response = self.lookup(category="not-a-category", unit="kg")

        self.assertContains(response, "Pick a category and unit")

    def test_the_panel_accepts_the_value_the_form_sends(self):
        self.make_sample()
        snapshot()

        # The listing form's select posts the category's primary key, while
        # page links use the slug. Both must open the panel.
        response = self.lookup(
            category=self.category.pk,
            unit=Listing.Unit.KILOGRAM,
        )

        self.assertNotContains(response, "Pick a category and unit")
        self.assertContains(response, "₱100.00")

    def test_history_accepts_the_value_the_form_sends(self):
        self.make_sample()
        snapshot()

        response = self.client.get(
            reverse("reference_history"),
            {"category": self.category.pk, "unit": Listing.Unit.KILOGRAM},
        )

        self.assertTrue(response.context["has_commodity"])
        self.assertContains(response, "₱100.00")

    def test_a_thin_commodity_says_there_is_no_reference(self):
        self.make_sample(count=MIN_SAMPLE - 1)
        snapshot()

        response = self.lookup(
            category=self.category.slug,
            unit=Listing.Unit.KILOGRAM,
        )

        self.assertContains(response, "Not enough recent prices")
        self.assertNotContains(response, "₱")

    def test_the_listing_form_includes_the_panel_hook(self):
        self.client.force_login(self.farmer)

        response = self.client.get(reverse("listing_create"))

        self.assertContains(response, reverse("reference_lookup"))
        self.assertContains(response, "reference-panel")


class ListingReferenceTests(TestCase):
    def setUp(self):
        self.farmer = make_farmer("detail-farmer")
        self.category = Category.objects.create(name="Detail Produce")
        self.listing = make_listing(self.farmer, self.category)
        self.detail_url = reverse("listing_detail", args=[self.listing.public_id])

    def make_sample(self):
        for _ in range(MIN_SAMPLE):
            make_listing(self.farmer, self.category)

    def test_the_listing_shows_the_reference_beside_the_price(self):
        self.make_sample()
        snapshot()

        response = self.client.get(self.detail_url)

        row = ReferencePrice.objects.get()
        self.assertContains(response, "Market reference")
        self.assertContains(response, "₱100.00")
        self.assertContains(response, f"{row.sample_size} listings")
        self.assertContains(
            response, "Source: active paid listings on this marketplace"
        )
        self.assertContains(response, "recorded ")

    def test_an_anonymous_visitor_sees_the_same_reference(self):
        self.make_sample()
        snapshot()

        response = self.client.get(self.detail_url)

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Market reference")

    def test_a_reference_from_before_today_is_marked_outdated(self):
        self.make_sample()
        snapshot(trading_date=timezone.localdate() - timedelta(days=1))

        response = self.client.get(self.detail_url)

        self.assertContains(response, "Market reference")
        self.assertContains(response, "Outdated")

    def test_todays_reference_is_not_marked_outdated(self):
        self.make_sample()
        snapshot()

        response = self.client.get(self.detail_url)

        self.assertNotContains(response, "Outdated")

    def test_no_reference_leaves_the_listing_alone(self):
        response = self.client.get(self.detail_url)

        self.assertNotContains(response, "Market reference")
        self.assertNotContains(response, "Outdated")

    def test_a_thin_commodity_says_no_reference_exists(self):
        response = self.client.get(self.detail_url)

        self.assertContains(response, "Not enough recent prices")
        self.assertContains(response, f"fewer than {MIN_SAMPLE}")


class HistoryTests(TestCase):
    def setUp(self):
        self.farmer = make_farmer("history-farmer")
        self.category = Category.objects.create(name="History Produce")
        for _ in range(MIN_SAMPLE):
            make_listing(self.farmer, self.category)
        today = timezone.localdate()
        for days in (0, 1, 2):
            snapshot(trading_date=today - timedelta(days=days))
        self.url = reverse("reference_history")
        self.params = {
            "category": self.category.slug,
            "unit": Listing.Unit.KILOGRAM,
        }

    def test_the_category_field_is_the_searchable_picker(self):
        response = self.client.get(self.url, self.params)

        self.assertContains(response, 'data-category-picker')
        self.assertContains(response, 'id="history-category-trigger"')
        self.assertContains(
            response,
            f'<option value="{self.category.slug}" selected>{self.category.name}</option>',
        )

    def test_the_page_lists_the_snapshots_newest_first(self):
        response = self.client.get(self.url, self.params)

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "pricing/history.html")
        rows = list(response.context["page_obj"].object_list)
        self.assertEqual(len(rows), 3)
        self.assertEqual(rows[0].trading_date, timezone.localdate())

    def test_the_page_names_the_source_and_the_trading_day(self):
        response = self.client.get(self.url, self.params)

        self.assertContains(
            response, "Source: active paid listings on this marketplace."
        )
        self.assertContains(response, "One row per trading")
        self.assertContains(
            response, timezone.localdate().strftime("%b %-d, %Y")
        )

    def test_the_range_filters_the_rows(self):
        today = timezone.localdate()

        response = self.client.get(
            self.url,
            {
                **self.params,
                "from": (today - timedelta(days=1)).isoformat(),
                "to": today.isoformat(),
            },
        )

        self.assertEqual(len(response.context["page_obj"].object_list), 2)

    def test_a_backwards_range_is_swapped_not_empty(self):
        today = timezone.localdate()

        response = self.client.get(
            self.url,
            {
                **self.params,
                "from": today.isoformat(),
                "to": (today - timedelta(days=2)).isoformat(),
            },
        )

        self.assertEqual(len(response.context["page_obj"].object_list), 3)

    def test_a_long_range_is_capped(self):
        today = timezone.localdate()

        response = self.client.get(
            self.url,
            {
                **self.params,
                "from": (today - timedelta(days=400)).isoformat(),
                "to": today.isoformat(),
            },
        )

        self.assertEqual(
            (response.context["until"] - response.context["since"]).days,
            365,
        )

    def test_without_a_commodity_the_page_asks_for_one(self):
        response = self.client.get(self.url)

        self.assertContains(response, "Pick a category and unit")

    def test_an_empty_range_says_so(self):
        response = self.client.get(
            self.url,
            {**self.params, "from": "2000-01-01", "to": "2000-01-02"},
        )

        self.assertContains(response, "No snapshots")

    def test_the_history_pages_by_day(self):
        today = timezone.localdate()
        for days in range(3, 25):
            snapshot(trading_date=today - timedelta(days=days))

        first_page = self.client.get(self.url, self.params)
        second_page = self.client.get(
            self.url,
            {**self.params, "page": 2},
        )

        self.assertEqual(first_page.context["page_obj"].paginator.count, 25)
        self.assertEqual(len(first_page.context["page_obj"]), 24)
        self.assertEqual(len(second_page.context["page_obj"]), 1)


class ImmutableHistoryTests(TestCase):
    def setUp(self):
        self.farmer = make_farmer("immutable-farmer")
        self.category = Category.objects.create(name="Immutable Produce")
        for _ in range(MIN_SAMPLE):
            make_listing(self.farmer, self.category)
        snapshot()
        self.row = ReferencePrice.objects.get()

    def test_a_stored_row_cannot_be_changed(self):
        self.row.median = Decimal("1.00")

        with self.assertRaises(ValidationError):
            self.row.save()

        self.row.refresh_from_db()
        self.assertEqual(self.row.median, Decimal("100.00"))

    def test_a_stored_row_cannot_be_deleted(self):
        with self.assertRaises(ValidationError):
            self.row.delete()

        self.assertTrue(ReferencePrice.objects.filter(pk=self.row.pk).exists())

    def test_a_queryset_delete_cannot_remove_the_log(self):
        with self.assertRaises(ValidationError):
            ReferencePrice.objects.all().delete()

        self.assertTrue(ReferencePrice.objects.filter(pk=self.row.pk).exists())

    def test_a_bulk_update_cannot_rewrite_the_day(self):
        with self.assertRaises(ValidationError):
            ReferencePrice.objects.filter(pk=self.row.pk).update(
                median=Decimal("1.00")
            )
        with self.assertRaises(ValidationError):
            ReferencePrice.objects.bulk_update([self.row], ["median"])

        self.row.refresh_from_db()
        self.assertEqual(self.row.median, Decimal("100.00"))

    def test_the_category_cannot_be_deleted(self):
        with self.assertRaises(ProtectedError):
            self.category.delete()

    def test_the_admin_offers_no_way_to_write_a_day(self):
        model_admin = ReferencePriceAdmin(ReferencePrice, django_admin.site)

        self.assertFalse(model_admin.has_add_permission(None))
        self.assertFalse(model_admin.has_change_permission(None))
        self.assertFalse(model_admin.has_delete_permission(None))

    def test_a_later_listing_edit_leaves_the_stored_day_alone(self):
        listing = Listing.objects.filter(
            category=self.category, status=Listing.Status.ACTIVE
        ).first()
        listing.price = Decimal("900.00")
        listing.save(update_fields=["price"])

        snapshot()

        self.row.refresh_from_db()
        self.assertEqual(self.row.median, Decimal("100.00"))
        self.assertEqual(
            ReferencePrice.objects.filter(
                category=self.category, trading_date=self.row.trading_date
            ).count(),
            1,
        )


class ExternalPriceCommandTests(TestCase):
    def setUp(self):
        self.category = Category.objects.create(name="External Produce")
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)

    def write(self, rows, headings=None):
        path = Path(self.folder.name) / "prices.csv"
        path.write_text(
            ",".join(headings or ("category", "unit", "date", "price"))
            + "\n"
            + "\n".join(rows)
            + "\n",
            encoding="utf-8",
        )
        return path

    def run_command(self, path, *args):
        output, errors = StringIO(), StringIO()
        call_command(
            "import_external_prices",
            str(path),
            *args,
            stdout=output,
            stderr=errors,
        )
        return output.getvalue(), errors.getvalue()

    def test_the_file_is_imported_with_its_source(self):
        path = self.write(
            [
                "External Produce,kg,2026-12-01,120.00",
                "External Produce,kg,2026-12-02,125.00",
            ]
        )

        output, _ = self.run_command(path)

        self.assertEqual(ExternalPrice.objects.count(), 2)
        self.assertIn("2 imported", output)
        self.assertEqual(
            set(ExternalPrice.objects.values_list("source", flat=True)),
            {"Department of Agriculture"},
        )

    def test_a_reimport_corrects_the_same_day(self):
        path = self.write(["External Produce,kg,2026-12-01,120.00"])
        self.run_command(path)
        path = self.write(["External Produce,kg,2026-12-01,130.00"])

        output, _ = self.run_command(path)

        self.assertEqual(ExternalPrice.objects.count(), 1)
        self.assertEqual(
            ExternalPrice.objects.get().price,
            Decimal("130.00"),
        )
        self.assertIn("1 corrected", output)

    def test_a_custom_source_is_stored(self):
        path = self.write(["External Produce,kg,2026-12-01,120.00"])

        self.run_command(path, "--source", "PSA Bantay Presyo")

        self.assertEqual(
            ExternalPrice.objects.get().source,
            "PSA Bantay Presyo",
        )

    def test_an_unknown_category_is_reported_and_skipped(self):
        path = self.write(["Not a Category,kg,2026-12-01,120.00"])

        output, errors = self.run_command(path)

        self.assertFalse(ExternalPrice.objects.exists())
        self.assertIn("is not a category", errors)
        self.assertIn("0 imported", output)

    def test_incomplete_rows_are_reported_and_skipped(self):
        path = self.write(
            [
                "External Produce,kg,,120.00",
                "External Produce,kg,2026-12-01,",
                "External Produce,truck,2026-12-01,120.00",
                "External Produce,kg,2026-12-01,-5",
            ]
        )

        _, errors = self.run_command(path)

        self.assertFalse(ExternalPrice.objects.exists())
        self.assertEqual(errors.count("skipped"), 4)

    def test_a_missing_file_is_refused(self):
        with self.assertRaises(CommandError):
            self.run_command(Path(self.folder.name) / "missing.csv")

    def test_a_file_without_the_headings_is_refused(self):
        path = self.write(
            ["External Produce,kg,2026-12-01,120.00"],
            headings=("produce", "unit", "date", "price"),
        )

        with self.assertRaises(CommandError):
            self.run_command(path)


@override_settings(STAFF_MFA_REQUIRED=False)
class StaffPriceComparisonTests(TestCase):
    def setUp(self):
        self.officer = make_officer()
        self.staff = make_farmer("compare-staff")
        self.staff.is_staff = True
        self.staff.save(update_fields=["is_staff"])
        self.buyer = make_user("compare-buyer", Profile.Role.BUYER)
        self.farmer = make_farmer("compare-farmer")
        self.category = Category.objects.create(name="Compare Produce")
        for _ in range(MIN_SAMPLE):
            make_listing(self.farmer, self.category)
        snapshot()
        self.url = reverse("staff_prices")

    def publish(self, price=Decimal("80.00")):
        ExternalPrice.objects.create(
            source="Department of Agriculture",
            category=self.category,
            unit=Listing.Unit.KILOGRAM,
            price_date=timezone.localdate(),
            price=price,
        )

    def test_the_officer_sees_both_prices_and_the_difference(self):
        self.publish()
        self.client.force_login(self.officer)

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Compare Produce")
        self.assertContains(response, "₱100.00")
        self.assertContains(response, "₱80.00")
        self.assertContains(response, "25.00%")

    def test_a_commodity_without_a_published_price_is_listed(self):
        self.client.force_login(self.officer)

        response = self.client.get(self.url)

        self.assertContains(response, "No published price")
        self.assertContains(response, "without a published price")
        self.assertEqual(response.context["missing_count"], 1)
        self.assertEqual(response.context["covered_count"], 0)

    def test_a_buyer_never_sees_the_page(self):
        self.client.force_login(self.buyer)

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 403)

    def test_the_monitor_links_to_the_page(self):
        self.client.force_login(self.staff)

        response = self.client.get(reverse("staff_monitor"))

        self.assertContains(response, self.url)


class ReferenceProvenanceTests(TestCase):
    def setUp(self):
        self.farmer = make_farmer("provenance-farmer")
        self.category = Category.objects.create(name="Provenance Produce")
        for _ in range(MIN_SAMPLE):
            make_listing(self.farmer, self.category)
        snapshot()
        self.row = ReferencePrice.objects.get()

    def test_the_lookup_names_the_source_and_recorded_time(self):
        response = self.client.get(
            reverse("reference_lookup"),
            {"category": self.category.slug, "unit": self.row.unit},
        )

        self.assertContains(
            response, "Source: active paid listings on this marketplace"
        )
        self.assertContains(response, "recorded ")

    def test_the_history_row_has_a_source_and_recorded_time(self):
        response = self.client.get(
            reverse("reference_history"),
            {"category": self.category.slug, "unit": self.row.unit},
        )

        self.assertContains(response, "Active paid listings")
        self.assertContains(response, "Recorded")

    def test_the_staff_comparison_names_the_marketplace_source(self):
        self.client.force_login(make_officer("provenance-officer"))

        response = self.client.get(reverse("staff_prices"))

        self.assertContains(
            response, "Source: active paid listings on this marketplace"
        )

    def test_the_detail_block_names_the_source_and_recorded_time(self):
        listing = make_listing(self.farmer, self.category)

        response = self.client.get(
            reverse("listing_detail", args=[listing.public_id])
        )

        self.assertContains(
            response, "Source: active paid listings on this marketplace"
        )
        self.assertContains(response, "recorded ")



# The one place the query budgets are stated: a regression fails here.
REFERENCE_LOOKUP_QUERIES = 2
LISTING_DETAIL_QUERIES = 4
# Browse now also counts the whole market for the landing page's banner: the
# public listing count and the farmer count. Both are constant, not per row.
# The filter sheet's price card adds one more: the cheapest and dearest
# asking price, which fixes its two ends and its five labels.
BROWSE_PAGE_QUERIES = 7


class QueryBudgetTests(TestCase):
    def setUp(self):
        farmers = [
            make_farmer(f"budget-farmer-{index}") for index in range(30)
        ]
        self.category = Category.objects.create(name="Budget Produce")
        for index in range(300):
            make_listing(farmers[index % 30], self.category)
        snapshot()
        self.listing = Listing.objects.first()

    def test_the_lookup_fragment_stays_flat(self):
        with self.assertNumQueries(REFERENCE_LOOKUP_QUERIES):
            self.client.get(
                reverse("reference_lookup"),
                {"category": self.category.slug, "unit": "kg"},
            )

    def test_a_listing_detail_stays_flat(self):
        with self.assertNumQueries(LISTING_DETAIL_QUERIES):
            self.client.get(
                reverse("listing_detail", args=[self.listing.public_id])
            )

    def test_a_browse_page_stays_flat(self):
        with self.assertNumQueries(BROWSE_PAGE_QUERIES):
            self.client.get(reverse("listings"))

from datetime import timedelta
from decimal import Decimal

from django.conf import settings
from django.core.exceptions import ValidationError
from django.test import RequestFactory, SimpleTestCase, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from accounts.models import Profile, User
from chat.models import ContactEvent, Conversation, Message, Offer
from listings.models import Category, Listing
from notifications.models import Notification
from orders.models import Order

from . import views
from auditlog.models import AuditEntry

from .models import PriceFlag, Report


def make_user(username, role=Profile.Role.BUYER, staff=False):
    user = User.objects.create_user(
        username=username,
        email=f"{username}@example.com",
        password="temporary-pass-1",
    )
    user.profile.role = role
    user.profile.save(update_fields=["role"])
    if staff:
        user.is_staff = True
        user.save(update_fields=["is_staff"])
    return user


def make_listing(
    farmer,
    category,
    title="Tomatoes",
    price=Decimal("100.00"),
    status=Listing.Status.ACTIVE,
):
    return Listing.objects.create(
        available_on="2026-12-01",
        farmer=farmer,
        category=category,
        title=title,
        description="Fresh from the farm.",
        price=price,
        stock_quantity=Decimal("10"),
        meetup_location="Public market",
        status=status,
    )


# The panel tests are about the panel, not about staff enrolment: the
# StaffMFARequiredMiddleware would otherwise redirect every staff request to
# the authenticator setup page. That middleware has its own tests.
@override_settings(STAFF_MFA_REQUIRED=False)
class MonitorAccessTests(TestCase):
    def setUp(self):
        self.url = reverse("staff_monitor")
        self.staff = make_user("staff", Profile.Role.FARMER, staff=True)
        self.buyer = make_user("buyer")

    def test_anonymous_visitors_are_sent_to_the_admin_login(self):
        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse("admin:login"), response.url)

    def test_a_signed_in_non_staff_visitor_is_refused(self):
        self.client.force_login(self.buyer)

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 403)

    def test_the_staff_link_opens_the_control_panel(self):
        panel = reverse("admin:index")

        self.client.force_login(self.buyer)
        self.assertNotContains(self.client.get(reverse("listings")), panel)

        self.client.force_login(self.staff)
        self.assertContains(self.client.get(reverse("listings")), panel)


@override_settings(STAFF_MFA_REQUIRED=False)
class MonitorPanelTests(TestCase):
    def setUp(self):
        self.staff = make_user("staff", Profile.Role.FARMER, staff=True)
        self.farmer = make_user("farmer", Profile.Role.FARMER)
        self.buyer = make_user("buyer")
        self.category = Category.objects.create(name="Monitor Produce")
        self.client.force_login(self.staff)

    def deal(self, listing, price=Decimal("100.00")):
        conversation = Conversation.objects.create(
            listing=listing,
            listing_title=listing.title,
            buyer=self.buyer,
            farmer=listing.farmer,
        )
        offer = Offer.objects.create(
            conversation=conversation,
            buyer=self.buyer,
            unit_price=price,
            unit="kg",
            quantity=Decimal("1.50"),
            status=Offer.Status.ACCEPTED,
            decided_at=timezone.now(),
        )
        return Order.record(offer)

    def test_staff_see_the_feeds_and_totals(self):
        listing = make_listing(self.farmer, self.category, title="Monitor eggplant")
        self.deal(listing)

        response = self.client.get(reverse("staff_monitor"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Monitor eggplant")
        self.assertContains(response, "₱150.00")  # 1.5 kg at ₱100.00
        self.assertContains(response, "Active listings")
        self.assertContains(response, "Farmers")

    def test_a_price_far_from_the_category_median_is_listed(self):
        for index in range(views.MIN_SAMPLE):
            make_listing(self.farmer, self.category, title=f"Even {index}")
        make_listing(
            self.farmer,
            self.category,
            title="Suspicious saffron",
            price=Decimal("900.00"),
        )

        response = self.client.get(reverse("staff_monitor"))

        self.assertContains(response, "Suspicious saffron")
        self.assertContains(response, "9.00×")
        self.assertNotContains(response, "No asking price is far")

    def test_a_price_near_the_median_is_not_flagged(self):
        for index in range(views.MIN_SAMPLE + 1):
            make_listing(self.farmer, self.category, title=f"Even {index}")

        response = self.client.get(reverse("staff_monitor"))

        self.assertContains(response, "No asking price is far")

    def test_a_category_needs_enough_listings_for_its_median(self):
        make_listing(self.farmer, self.category, title="Cheap one", price=Decimal("5.00"))
        make_listing(
            self.farmer,
            self.category,
            title="Wild one",
            price=Decimal("5000.00"),
        )

        response = self.client.get(reverse("staff_monitor"))

        # The listing still shows in the latest-listings feed; what must not
        # appear is the outlier table, which only renders with a median.
        self.assertContains(response, "Wild one")
        self.assertNotContains(response, "Category median")
        self.assertContains(response, "No asking price is far")

    def test_drafts_stay_out_of_the_price_sample(self):
        for index in range(views.MIN_SAMPLE):
            make_listing(self.farmer, self.category, title=f"Draft {index}",
                         status=Listing.Status.DRAFT)
        make_listing(
            self.farmer,
            self.category,
            title="Draft saffron",
            price=Decimal("900.00"),
            status=Listing.Status.DRAFT,
        )

        response = self.client.get(reverse("staff_monitor"))

        self.assertContains(response, "No asking price is far")
        self.assertNotContains(response, "9.00×")


@override_settings(STAFF_MFA_REQUIRED=False)
class PriceFlagTests(TestCase):
    """Flagging a price, and settling it from the queue."""

    def setUp(self):
        self.staff = make_user("staff", Profile.Role.FARMER, staff=True)
        self.farmer = make_user("farmer", Profile.Role.FARMER)
        self.category = Category.objects.create(name="Flag Produce")
        self.client.force_login(self.staff)
        self.listing = make_listing(
            self.farmer,
            self.category,
            title="Pricey saffron",
            price=Decimal("900.00"),
        )
        self.flag_url = reverse(
            "staff_flag_price", args=[self.listing.public_id]
        )

    def test_staff_flag_a_listing_with_its_evidence(self):
        response = self.client.post(self.flag_url, follow=True)

        flag = PriceFlag.objects.get()
        self.assertEqual(flag.status, PriceFlag.Status.OPEN)
        self.assertEqual(flag.listing, self.listing)
        self.assertEqual(flag.listing_title, "Pricey saffron")
        self.assertEqual(flag.price, Decimal("900.00"))
        self.assertEqual(flag.flagged_by, self.staff)
        self.assertContains(response, "Pricing queue (1)")

    def test_the_ratio_is_stored_when_a_median_exists(self):
        for index in range(views.MIN_SAMPLE):
            make_listing(
                self.farmer,
                self.category,
                title=f"Even {index}",
                price=Decimal("100.00"),
            )

        self.client.post(self.flag_url)

        flag = PriceFlag.objects.get()
        self.assertEqual(flag.median_price, Decimal("100.00"))
        self.assertEqual(flag.ratio, Decimal("9.00"))
        self.assertEqual(flag.direction, "above")

    def test_flagging_twice_keeps_one_open_flag(self):
        self.client.post(self.flag_url)
        response = self.client.post(self.flag_url, follow=True)

        self.assertEqual(PriceFlag.objects.count(), 1)
        self.assertContains(response, "already flagged")

    def test_a_non_staff_visitor_cannot_flag(self):
        buyer = make_user("random-buyer")
        self.client.force_login(buyer)

        response = self.client.post(self.flag_url)

        self.assertEqual(response.status_code, 403)
        self.assertFalse(PriceFlag.objects.exists())

    def test_clearing_a_flag_frees_the_listing_for_a_new_one(self):
        self.client.post(self.flag_url)
        flag = PriceFlag.objects.get()

        response = self.client.post(
            reverse("staff_flag_resolve", args=[flag.pk]),
            {"outcome": PriceFlag.Status.CLEARED, "note": "Price checked."},
            follow=True,
        )

        flag.refresh_from_db()
        self.assertEqual(flag.status, PriceFlag.Status.CLEARED)
        self.assertEqual(flag.resolved_by, self.staff)
        self.assertIsNotNone(flag.resolved_at)
        self.assertEqual(flag.note, "Price checked.")
        self.assertContains(response, "Pricey saffron")

        self.client.post(self.flag_url)
        self.assertEqual(PriceFlag.objects.count(), 2)

    def test_an_unknown_outcome_changes_nothing(self):
        self.client.post(self.flag_url)
        flag = PriceFlag.objects.get()

        self.client.post(
            reverse("staff_flag_resolve", args=[flag.pk]),
            {"outcome": "maybe"},
        )

        flag.refresh_from_db()
        self.assertEqual(flag.status, PriceFlag.Status.OPEN)
        self.assertIsNone(flag.resolved_at)

    def test_a_settled_flag_is_not_settled_twice(self):
        self.client.post(self.flag_url)
        flag = PriceFlag.objects.get()
        url = reverse("staff_flag_resolve", args=[flag.pk])
        self.client.post(url, {"outcome": PriceFlag.Status.CLEARED})

        self.client.post(url, {"outcome": PriceFlag.Status.ACTIONED})

        flag.refresh_from_db()
        self.assertEqual(flag.status, PriceFlag.Status.CLEARED)

    def test_the_queue_lists_open_flags(self):
        self.client.post(self.flag_url)

        response = self.client.get(reverse("staff_flags"))

        self.assertContains(response, "Pricey saffron")
        self.assertContains(response, "1 open")
        self.assertContains(response, "Cleared — price is fine")

    def test_a_deleted_listing_keeps_its_flag_history(self):
        self.client.post(self.flag_url)

        self.listing.delete()

        flag = PriceFlag.objects.get()
        self.assertIsNone(flag.listing)
        self.assertEqual(flag.listing_title, "Pricey saffron")
        self.assertContains(self.client.get(reverse("staff_flags")), "listing deleted")


@override_settings(STAFF_MFA_REQUIRED=False)
class ReportTests(TestCase):
    """Filing a complaint, and settling it from the staff queue."""

    def setUp(self):
        self.staff = make_user("staff", Profile.Role.FARMER, staff=True)
        self.farmer = make_user("farmer", Profile.Role.FARMER)
        self.buyer = make_user("buyer")
        self.category = Category.objects.create(name="Report Produce")
        self.listing = make_listing(self.farmer, self.category, title="Reported okra")
        self.url = reverse("report_create") + f"?listing={self.listing.public_id}"

    def test_a_buyer_reports_a_listing(self):
        self.client.force_login(self.buyer)

        response = self.client.post(
            self.url,
            {"message": "The photo does not match what arrived."},
            follow=True,
        )

        report = Report.objects.get()
        self.assertEqual(report.kind, Report.Kind.LISTING)
        self.assertEqual(report.subject_label, "Reported okra")
        self.assertEqual(report.listing, self.listing)
        self.assertEqual(report.reporter, self.buyer)
        self.assertEqual(report.status, Report.Status.OPEN)
        self.assertContains(response, "Thanks — staff will review your report.")

    def test_a_short_message_is_refused(self):
        self.client.force_login(self.buyer)

        response = self.client.post(self.url, {"message": "bad"})

        self.assertEqual(response.status_code, 200)
        self.assertFalse(Report.objects.exists())
        self.assertContains(response, "Add a little more detail")

    def test_a_farmer_cannot_report_their_own_listing(self):
        self.client.force_login(self.farmer)

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 302)
        self.assertFalse(Report.objects.exists())

    def test_a_generic_report_reads_as_a_problem(self):
        self.client.force_login(self.buyer)

        response = self.client.get(reverse("report_create"))

        self.assertContains(response, "Report a problem")
        self.assertNotContains(response, "Report report")
        self.assertNotContains(response, "You are reporting")

    def test_a_listing_report_still_names_the_listing(self):
        self.client.force_login(self.buyer)

        response = self.client.get(self.url)

        self.assertContains(response, "Report listing")
        self.assertContains(response, "You are reporting")
        self.assertContains(response, "Reported okra")

    def test_an_anonymous_visitor_is_sent_to_login(self):
        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse("account_login"), response.url)

    def test_an_account_can_be_reported(self):
        self.client.force_login(self.buyer)

        self.client.post(
            reverse("report_create") + f"?user={self.farmer.username}",
            {"message": "Kept asking me to pay outside the app."},
        )

        report = Report.objects.get()
        self.assertEqual(report.kind, Report.Kind.USER)
        self.assertEqual(report.reported_user, self.farmer)

    def test_the_queue_lists_open_reports_and_settles_them(self):
        Report.objects.create(
            reporter=self.buyer,
            kind=Report.Kind.LISTING,
            listing=self.listing,
            subject_label="Reported okra",
            message="The photo does not match.",
        )
        self.client.force_login(self.staff)

        queue = self.client.get(reverse("staff_reports"))
        self.assertContains(queue, "Reported okra")
        self.assertContains(queue, "1 open")

        report = Report.objects.get()
        response = self.client.post(
            reverse("staff_report_resolve", args=[report.pk]),
            {"outcome": Report.Status.RESOLVED, "note": "Seller warned."},
            follow=True,
        )

        report.refresh_from_db()
        self.assertEqual(report.status, Report.Status.RESOLVED)
        self.assertEqual(report.resolution, "Seller warned.")
        self.assertEqual(report.resolved_by, self.staff)
        self.assertIsNotNone(report.resolved_at)
        self.assertContains(response, "Seller warned.")

    def test_an_unknown_outcome_changes_nothing(self):
        report = Report.objects.create(
            reporter=self.buyer,
            subject_label="Something",
            message="A complaint.",
        )
        self.client.force_login(self.staff)

        self.client.post(
            reverse("staff_report_resolve", args=[report.pk]),
            {"outcome": "ignored"},
        )

        report.refresh_from_db()
        self.assertEqual(report.status, Report.Status.OPEN)

    def test_a_non_staff_visitor_cannot_open_the_queue(self):
        self.client.force_login(self.buyer)

        response = self.client.get(reverse("staff_reports"))

        self.assertEqual(response.status_code, 403)


@override_settings(STAFF_MFA_REQUIRED=False)
class AccountManagementTests(TestCase):
    """Staff changing a role or suspending an account."""

    def setUp(self):
        self.staff = make_user("staff", Profile.Role.FARMER, staff=True)
        self.farmer = make_user("farmer", Profile.Role.FARMER)
        self.buyer = make_user("shopper")
        self.category = Category.objects.create(name="Account Produce")
        self.listing = make_listing(
            self.farmer, self.category, title="Suspended carrots"
        )
        self.client.force_login(self.staff)

    def test_the_page_lists_accounts_for_staff_only(self):
        page = self.client.get(reverse("staff_users"))
        self.assertContains(page, "shopper@example.com")
        self.assertContains(page, "farmer@example.com")

        self.client.force_login(self.buyer)
        self.assertEqual(
            self.client.get(reverse("staff_users")).status_code, 403
        )

    def test_the_role_filter_narrows_the_list(self):
        response = self.client.get(reverse("staff_users"), {"role": "buyer"})

        self.assertContains(response, "shopper@example.com")
        self.assertNotContains(response, "farmer@example.com")

    def test_search_finds_an_account_by_email(self):
        response = self.client.get(reverse("staff_users"), {"q": "shopper@"})

        self.assertContains(response, "shopper@example.com")
        self.assertNotContains(response, "farmer@example.com")

    def test_suspending_an_account_hides_its_listings(self):
        response = self.client.post(
            reverse("staff_user_status", args=[self.farmer.pk]), follow=True
        )

        self.farmer.refresh_from_db()
        self.assertFalse(self.farmer.is_active)
        self.assertContains(response, "suspended")

        browse = self.client.get(reverse("listings"))
        self.assertNotContains(browse, "Suspended carrots")

    def test_reinstating_brings_the_listings_back(self):
        self.client.post(reverse("staff_user_status", args=[self.farmer.pk]))
        self.client.post(reverse("staff_user_status", args=[self.farmer.pk]))

        self.farmer.refresh_from_db()
        self.assertTrue(self.farmer.is_active)
        self.assertContains(self.client.get(reverse("listings")), "Suspended carrots")

    def test_staff_cannot_suspend_themselves(self):
        self.client.post(reverse("staff_user_status", args=[self.staff.pk]))

        self.staff.refresh_from_db()
        self.assertTrue(self.staff.is_active)

    def test_a_suspension_keeps_the_reason_it_was_given(self):
        self.client.post(
            reverse("staff_user_status", args=[self.farmer.pk]),
            {"note": "Repeated no-shows"},
        )

        entry = AuditEntry.objects.get(
            action=AuditEntry.Action.ACCOUNT_SUSPENDED
        )
        self.assertIn("Repeated no-shows", entry.detail)

    def test_a_suspension_without_a_reason_is_still_recorded(self):
        self.client.post(reverse("staff_user_status", args=[self.farmer.pk]))

        entry = AuditEntry.objects.get(
            action=AuditEntry.Action.ACCOUNT_SUSPENDED
        )
        self.assertEqual(entry.detail, "")

    def test_the_queue_asks_before_it_suspends(self):
        self.client.force_login(self.staff)

        response = self.client.get(reverse("staff_users"))

        self.assertContains(response, 'name="note"')
        self.assertContains(response, "Suspend account")

    def test_changing_a_role(self):
        self.client.post(
            reverse("staff_user_role", args=[self.buyer.pk]),
            {"role": Profile.Role.FARMER},
        )

        self.buyer.profile.refresh_from_db()
        self.assertEqual(self.buyer.profile.role, Profile.Role.FARMER)

    def test_an_unknown_role_changes_nothing(self):
        self.client.post(
            reverse("staff_user_role", args=[self.buyer.pk]),
            {"role": "admin"},
        )

        self.buyer.profile.refresh_from_db()
        self.assertEqual(self.buyer.profile.role, Profile.Role.BUYER)

    def test_a_non_staff_visitor_cannot_change_anything(self):
        self.client.force_login(self.buyer)

        status = self.client.post(
            reverse("staff_user_status", args=[self.farmer.pk])
        )
        role = self.client.post(
            reverse("staff_user_role", args=[self.farmer.pk]),
            {"role": Profile.Role.BUYER},
        )

        self.assertEqual(status.status_code, 403)
        self.assertEqual(role.status_code, 403)
        self.farmer.refresh_from_db()
        self.farmer.profile.refresh_from_db()
        self.assertTrue(self.farmer.is_active)
        self.assertEqual(self.farmer.profile.role, Profile.Role.FARMER)


@override_settings(STAFF_MFA_REQUIRED=False)
class AnalyticsTests(TestCase):
    """The system report page: totals over a chosen window."""

    def setUp(self):
        self.staff = make_user("staff", Profile.Role.FARMER, staff=True)
        self.farmer = make_user("farmer", Profile.Role.FARMER)
        self.buyer = make_user("buyer")
        self.category = Category.objects.create(name="Analytics Produce")
        listing = make_listing(self.farmer, self.category, title="Analytics melon")
        conversation = Conversation.objects.create(
            listing=listing,
            listing_title=listing.title,
            buyer=self.buyer,
            farmer=self.farmer,
        )
        offer = Offer.objects.create(
            conversation=conversation,
            buyer=self.buyer,
            unit_price=Decimal("100.00"),
            unit="kg",
            quantity=Decimal("1.50"),
            status=Offer.Status.ACCEPTED,
            decided_at=timezone.now(),
        )
        Order.record(offer)
        self.client.force_login(self.staff)

    def test_staff_see_the_totals(self):
        response = self.client.get(reverse("staff_analytics"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "System reports")
        self.assertContains(response, "₱150.00")  # the agreed value
        self.assertContains(response, "Analytics Produce")  # the category table

    def test_the_window_is_validated(self):
        fallback = self.client.get(reverse("staff_analytics"), {"days": "abc"})
        self.assertEqual(fallback.context["days"], 30)

        too_wide = self.client.get(reverse("staff_analytics"), {"days": "9999"})
        self.assertEqual(too_wide.context["days"], 30)

        week = self.client.get(reverse("staff_analytics"), {"days": "7"})
        self.assertEqual(week.context["days"], 7)

    def test_a_non_staff_visitor_is_refused(self):
        self.client.force_login(self.buyer)

        response = self.client.get(reverse("staff_analytics"))

        self.assertEqual(response.status_code, 403)


@override_settings(STAFF_MFA_REQUIRED=False)
class PrivilegedRoleTests(TestCase):
    """Only a super-administrator grants the market data officer role."""

    def setUp(self):
        self.staff = make_user("role-staff", staff=True)
        self.root = make_user("role-root", staff=True)
        self.root.is_superuser = True
        self.root.save(update_fields=["is_superuser"])
        self.subject = make_user("role-subject")

    def test_staff_cannot_mint_an_officer(self):
        self.client.force_login(self.staff)

        response = self.client.post(
            reverse("staff_user_role", args=[self.subject.pk]),
            {"role": "officer"},
            follow=True,
        )

        self.subject.profile.refresh_from_db()
        self.assertEqual(self.subject.profile.role, Profile.Role.BUYER)
        self.assertContains(response, "super-administrator")

    def test_a_superuser_can_mint_an_officer(self):
        self.client.force_login(self.root)

        self.client.post(
            reverse("staff_user_role", args=[self.subject.pk]), {"role": "officer"}
        )

        self.subject.profile.refresh_from_db()
        self.assertEqual(self.subject.profile.role, Profile.Role.MARKET_OFFICER)

    def test_staff_cannot_take_the_role_away(self):
        self.subject.profile.role = Profile.Role.MARKET_OFFICER
        self.subject.profile.save(update_fields=["role"])
        self.client.force_login(self.staff)

        self.client.post(
            reverse("staff_user_role", args=[self.subject.pk]), {"role": "buyer"}
        )

        self.subject.profile.refresh_from_db()
        self.assertEqual(self.subject.profile.role, Profile.Role.MARKET_OFFICER)

    def test_a_superuser_can_take_the_role_away(self):
        self.subject.profile.role = Profile.Role.MARKET_OFFICER
        self.subject.profile.save(update_fields=["role"])
        self.client.force_login(self.root)

        self.client.post(
            reverse("staff_user_role", args=[self.subject.pk]), {"role": "buyer"}
        )

        self.subject.profile.refresh_from_db()
        self.assertEqual(self.subject.profile.role, Profile.Role.BUYER)


@override_settings(STAFF_MFA_REQUIRED=False)
class StaffCreationTests(TestCase):
    """A staff account is created by a super-administrator, without a password."""

    def setUp(self):
        self.staff = make_user("creator-staff", staff=True)
        self.root = make_user("creator-root", staff=True)
        self.root.is_superuser = True
        self.root.save(update_fields=["is_superuser"])

    def test_a_staff_account_is_not_offered_the_form(self):
        self.client.force_login(self.staff)

        response = self.client.get(reverse("staff_users"))

        self.assertNotContains(response, reverse("staff_user_create"))

    def test_a_staff_account_cannot_create_staff(self):
        self.client.force_login(self.staff)

        response = self.client.post(
            reverse("staff_user_create"),
            {"email": "new-staff@example.com", "role": "buyer"},
        )

        self.assertEqual(response.status_code, 403)
        self.assertFalse(
            User.objects.filter(email="new-staff@example.com").exists()
        )

    def test_a_superuser_creates_a_staff_account_without_a_password(self):
        self.client.force_login(self.root)

        self.client.post(
            reverse("staff_user_create"),
            {"email": "new-staff@example.com", "role": "officer"},
        )

        account = User.objects.get(email="new-staff@example.com")
        self.assertTrue(account.is_staff)
        self.assertFalse(account.has_usable_password())
        self.assertEqual(account.profile.role, Profile.Role.MARKET_OFFICER)

    def test_a_duplicate_email_is_refused_case_insensitively(self):
        make_user("taken-address")
        User.objects.filter(username="taken-address").update(
            email="taken@example.com"
        )
        self.client.force_login(self.root)

        response = self.client.post(
            reverse("staff_user_create"),
            {"email": "TAKEN@example.com", "role": "buyer"},
            follow=True,
        )

        self.assertEqual(
            User.objects.filter(email__iexact="taken@example.com").count(), 1
        )
        self.assertContains(response, "already uses that email")


@override_settings(STAFF_MFA_REQUIRED=False)
class OwnerClosureLabelTests(TestCase):
    """A closed account is not mistaken for a suspended one."""

    def setUp(self):
        self.staff = make_user("label-staff", staff=True)
        self.buyer = make_user("label-buyer")
        self.client.force_login(self.staff)

    def test_the_panel_names_an_owner_closure(self):
        from django.utils import timezone

        self.buyer.profile.deactivated_at = timezone.now()
        self.buyer.profile.deactivated_by = self.buyer
        self.buyer.profile.save(
            update_fields=["deactivated_at", "deactivated_by"]
        )
        self.buyer.is_active = False
        self.buyer.save(update_fields=["is_active"])

        response = self.client.get(reverse("staff_users"), {"q": "label-buyer"})

        self.assertContains(response, "Closed by owner")

    def test_a_staff_suspension_still_reads_suspended(self):
        self.client.post(reverse("staff_user_status", args=[self.buyer.pk]))

        response = self.client.get(reverse("staff_users"), {"q": "label-buyer"})

        self.assertContains(response, "Suspended")



@override_settings(STAFF_MFA_REQUIRED=False)
class DisputeTests(TestCase):
    """A dispute opened from a deal carries the record staff need."""

    def setUp(self):
        self.staff = make_user("staff", Profile.Role.FARMER, staff=True)
        self.farmer = make_user("farmer", Profile.Role.FARMER)
        self.buyer = make_user("buyer")
        self.outsider = make_user("outsider")
        self.category = Category.objects.create(name="Dispute Produce")
        self.listing = make_listing(
            self.farmer, self.category, title="Disputed pechay"
        )
        self.conversation = Conversation.objects.create(
            listing=self.listing,
            listing_title=self.listing.title,
            buyer=self.buyer,
            farmer=self.farmer,
        )
        self.offer = Offer.objects.create(
            conversation=self.conversation,
            buyer=self.buyer,
            unit_price=Decimal("8.00"),
            unit="kg",
            quantity=Decimal("5.00"),
            status=Offer.Status.ACCEPTED,
            decided_at=timezone.now(),
        )
        self.order = Order.record(self.offer)
        self.url = reverse("report_create") + f"?order={self.order.public_id}"

    def test_a_buyer_opens_a_dispute_about_the_deal(self):
        self.client.force_login(self.buyer)

        self.client.post(self.url, {"message": "The delivery never arrived."})

        report = Report.objects.get()
        self.assertEqual(report.kind, Report.Kind.ORDER)
        self.assertEqual(report.order, self.order)
        self.assertEqual(report.listing, self.listing)
        self.assertEqual(report.reported_user, self.farmer)
        self.assertEqual(report.subject_label, "Disputed pechay — ₱40.00")

    def test_the_farmer_reports_the_buyer_of_the_same_deal(self):
        self.client.force_login(self.farmer)

        self.client.post(self.url, {"message": "The buyer never paid."})

        self.assertEqual(Report.objects.get().reported_user, self.buyer)

    def test_a_stranger_cannot_open_a_dispute_about_the_deal(self):
        self.client.force_login(self.outsider)

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 404)
        self.assertFalse(Report.objects.exists())

    def test_the_thread_links_to_the_deal_report(self):
        self.client.force_login(self.buyer)

        response = self.client.get(
            reverse("chat_thread", args=[self.conversation.public_id])
        )

        self.assertContains(response, f"?order={self.order.public_id}")

    def test_the_staff_page_shows_the_deal_and_the_contact_log(self):
        ContactEvent.objects.create(
            conversation=self.conversation,
            buyer=self.buyer,
            farmer=self.farmer,
            listing=self.listing,
            listing_public_id=self.listing.public_id,
            listing_title=self.listing.title,
        )
        Message.objects.create(
            conversation=self.conversation,
            sender=self.buyer,
            body="When can we meet?",
        )
        report = Report.objects.create(
            reporter=self.buyer,
            kind=Report.Kind.ORDER,
            order=self.order,
            listing=self.listing,
            reported_user=self.farmer,
            subject_label="Disputed pechay — ₱40.00",
            message="Nothing arrived.",
        )
        self.client.force_login(self.staff)

        response = self.client.get(
            reverse("staff_report_detail", args=[report.pk])
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "₱40.00")
        self.assertContains(response, "5 kg at ₱8.00")
        self.assertContains(response, "contacted")
        self.assertContains(response, "When can we meet?")

    def test_a_non_staff_visitor_cannot_open_the_report_page(self):
        report = Report.objects.create(
            reporter=self.buyer,
            subject_label="Something",
            message="A complaint.",
        )
        self.client.force_login(self.buyer)

        response = self.client.get(
            reverse("staff_report_detail", args=[report.pk])
        )

        self.assertEqual(response.status_code, 403)


@override_settings(STAFF_MFA_REQUIRED=False)
class EscalationTests(TestCase):
    """A named fraud reason reaches staff and can end in a suspension."""

    def setUp(self):
        self.staff = make_user("staff", Profile.Role.FARMER, staff=True)
        self.second_staff = make_user(
            "staff-two", Profile.Role.FARMER, staff=True
        )
        self.farmer = make_user("farmer", Profile.Role.FARMER)
        self.buyer = make_user("buyer")
        self.category = Category.objects.create(name="Escalation Produce")
        self.listing = make_listing(
            self.farmer, self.category, title="Shady cabbage"
        )

    def file(self, reason=Report.Reason.FRAUD):
        self.client.force_login(self.buyer)
        data = {"message": "The price changed after we agreed."}
        if reason is not None:
            data["reason"] = reason
        return self.client.post(
            reverse("report_create") + f"?listing={self.listing.public_id}",
            data,
        )

    def test_a_fraud_report_notifies_every_active_staff_account(self):
        self.file(Report.Reason.FRAUD)

        report = Report.objects.get()
        self.assertEqual(report.reason, Report.Reason.FRAUD)
        recipients = set(
            Notification.objects.filter(
                kind=Notification.Kind.REPORT
            ).values_list("recipient_id", flat=True)
        )
        self.assertEqual(
            recipients, {self.staff.pk, self.second_staff.pk}
        )

        notification = Notification.objects.get(recipient=self.staff)
        self.assertEqual(
            notification.url,
            reverse("staff_report_detail", args=[report.pk]),
        )
        self.assertIn("Fraud", notification.title)

    def test_a_general_report_is_not_escalated(self):
        self.file(None)

        self.assertFalse(
            Notification.objects.filter(
                kind=Notification.Kind.REPORT
            ).exists()
        )

    def test_suspending_from_the_report_deactivates_the_account(self):
        self.file(Report.Reason.FRAUD)
        report = Report.objects.get()
        self.client.force_login(self.staff)

        response = self.client.post(
            reverse("staff_report_suspend", args=[report.pk]), follow=True
        )

        self.farmer.refresh_from_db()
        report.refresh_from_db()
        self.assertFalse(self.farmer.is_active)
        self.assertEqual(report.suspended_user, self.farmer)
        self.assertIsNotNone(report.suspended_at)
        self.assertContains(response, "is suspended pending investigation")

    def test_a_second_suspension_is_refused(self):
        self.file(Report.Reason.FRAUD)
        report = Report.objects.get()
        self.client.force_login(self.staff)
        url = reverse("staff_report_suspend", args=[report.pk])

        self.client.post(url)
        self.farmer.is_active = True
        self.farmer.save(update_fields=["is_active"])
        response = self.client.post(url, follow=True)

        self.farmer.refresh_from_db()
        self.assertTrue(self.farmer.is_active)
        self.assertContains(response, "already suspended from this report")

    def test_a_superuser_cannot_be_suspended_from_a_report(self):
        root = make_user("root", Profile.Role.FARMER, staff=True)
        root.is_superuser = True
        root.save(update_fields=["is_superuser"])
        report = Report.objects.create(
            reporter=self.buyer,
            kind=Report.Kind.USER,
            reported_user=root,
            subject_label="Root",
            message="A complaint.",
            reason=Report.Reason.ABUSE,
        )
        self.client.force_login(self.staff)

        self.client.post(reverse("staff_report_suspend", args=[report.pk]))

        root.refresh_from_db()
        self.assertTrue(root.is_active)

    def test_a_non_staff_visitor_cannot_suspend(self):
        report = Report.objects.create(
            reporter=self.buyer,
            subject_label="Something",
            message="A complaint.",
        )
        self.client.force_login(self.farmer)

        response = self.client.post(
            reverse("staff_report_suspend", args=[report.pk])
        )

        self.assertEqual(response.status_code, 403)


@override_settings(STAFF_MFA_REQUIRED=False)
class PricingAccessTests(TestCase):
    """An investigation suspends one power, not the account."""

    def setUp(self):
        self.root = make_user("root", Profile.Role.FARMER, staff=True)
        self.root.is_superuser = True
        self.root.save(update_fields=["is_superuser"])
        self.staff = make_user("staff", Profile.Role.FARMER, staff=True)
        self.officer = make_user("officer", Profile.Role.MARKET_OFFICER)

    def toggle(self, account, note="Under investigation"):
        self.client.force_login(self.root)
        return self.client.post(
            reverse("staff_user_pricing", args=[account.pk]),
            {"note": note},
        )

    def test_a_suspended_staff_account_loses_only_the_price_pages(self):
        self.toggle(self.staff)
        self.client.force_login(self.staff)

        self.assertEqual(
            self.client.get(reverse("staff_prices")).status_code, 403
        )
        self.assertEqual(
            self.client.get(reverse("staff_flags")).status_code, 403
        )
        self.assertEqual(
            self.client.get(reverse("staff_analytics")).status_code, 403
        )
        self.assertEqual(
            self.client.get(reverse("staff_monitor")).status_code, 200
        )

    def test_a_suspended_officer_loses_the_market_pages(self):
        self.toggle(self.officer)
        self.client.force_login(self.officer)

        self.assertEqual(
            self.client.get(reverse("staff_prices")).status_code, 403
        )

    def test_the_suspension_is_recorded_and_can_be_lifted(self):
        self.toggle(self.staff, "Price file looked edited")

        self.staff.profile.refresh_from_db()
        self.assertIsNotNone(self.staff.profile.pricing_suspended_at)
        self.assertEqual(self.staff.profile.pricing_suspended_by, self.root)
        self.assertEqual(
            self.staff.profile.pricing_suspension_note,
            "Price file looked edited",
        )

        self.toggle(self.staff)

        self.staff.profile.refresh_from_db()
        self.assertIsNone(self.staff.profile.pricing_suspended_at)
        self.assertEqual(self.staff.profile.pricing_suspension_note, "")
        self.client.force_login(self.staff)
        self.assertEqual(
            self.client.get(reverse("staff_prices")).status_code, 200
        )

    def test_a_plain_staff_account_cannot_toggle_it(self):
        self.client.force_login(self.staff)

        response = self.client.post(
            reverse("staff_user_pricing", args=[self.officer.pk])
        )

        self.assertEqual(response.status_code, 403)
        self.officer.profile.refresh_from_db()
        self.assertIsNone(self.officer.profile.pricing_suspended_at)

    def test_a_superuser_cannot_suspend_their_own_price_access(self):
        self.client.force_login(self.root)

        self.client.post(
            reverse("staff_user_pricing", args=[self.root.pk])
        )

        self.root.profile.refresh_from_db()
        self.assertIsNone(self.root.profile.pricing_suspended_at)


@override_settings(STAFF_MFA_REQUIRED=False)
class AuditLogTests(TestCase):
    def setUp(self):
        self.staff = make_user("audit-staff", Profile.Role.FARMER, staff=True)
        self.buyer = make_user("audit-buyer")
        self.category, _ = Category.objects.get_or_create(name="Tomato")
        self.listing = make_listing(self.staff, self.category)

    def test_an_entry_cannot_be_changed(self):
        entry = AuditEntry.objects.create(
            actor=self.staff,
            action=AuditEntry.Action.PRICE_FLAGGED,
            subject_label="Tomatoes",
        )
        entry.detail = "rewritten"

        with self.assertRaises(ValidationError):
            entry.save()
        entry.refresh_from_db()
        self.assertEqual(entry.detail, "")

    def test_entries_cannot_be_deleted_one_by_one_or_in_bulk(self):
        entry = AuditEntry.objects.create(
            actor=self.staff,
            action=AuditEntry.Action.PRICE_FLAGGED,
            subject_label="Tomatoes",
        )

        with self.assertRaises(ValidationError):
            entry.delete()
        with self.assertRaises(ValidationError):
            AuditEntry.objects.all().delete()
        self.assertEqual(AuditEntry.objects.count(), 1)

    def test_flagging_a_price_records_who_did_it(self):
        self.client.force_login(self.staff)

        self.client.post(
            reverse("staff_flag_price", args=[self.listing.public_id])
        )

        entry = AuditEntry.objects.get()
        self.assertEqual(entry.actor, self.staff)
        self.assertEqual(entry.action, AuditEntry.Action.PRICE_FLAGGED)
        self.assertEqual(entry.subject_label, self.listing.title)
        self.assertIn("Tomato", entry.detail)

    def test_resolving_a_flag_records_the_outcome(self):
        self.client.force_login(self.staff)
        self.client.post(
            reverse("staff_flag_price", args=[self.listing.public_id])
        )
        flag = PriceFlag.objects.get()

        self.client.post(
            reverse("staff_flag_resolve", args=[flag.pk]),
            {"outcome": PriceFlag.Status.ACTIONED, "note": "Price raised."},
        )

        entry = AuditEntry.objects.get(
            action=AuditEntry.Action.PRICE_FLAG_ACTIONED
        )
        self.assertEqual(entry.actor, self.staff)
        self.assertEqual(entry.subject_label, self.listing.title)
        self.assertEqual(entry.detail, "Price raised.")

    def test_suspending_an_account_records_it(self):
        self.client.force_login(self.staff)

        self.client.post(reverse("staff_user_status", args=[self.buyer.pk]))

        entry = AuditEntry.objects.get()
        self.assertEqual(entry.actor, self.staff)
        self.assertEqual(entry.action, AuditEntry.Action.ACCOUNT_SUSPENDED)
        self.assertEqual(entry.subject_label, self.buyer.profile.public_name)

    def test_changing_a_role_records_both_sides(self):
        self.client.force_login(self.staff)

        self.client.post(
            reverse("staff_user_role", args=[self.buyer.pk]),
            {"role": Profile.Role.FARMER},
        )

        entry = AuditEntry.objects.get()
        self.assertEqual(entry.actor, self.staff)
        self.assertEqual(entry.action, AuditEntry.Action.ROLE_CHANGED)
        self.assertEqual(entry.detail, "buyer -> farmer")


@override_settings(STAFF_MFA_REQUIRED=False)
class AuditPageTests(TestCase):
    def setUp(self):
        self.staff = make_user("audit-page-staff", Profile.Role.FARMER, staff=True)
        self.other = make_user("audit-page-other", Profile.Role.FARMER, staff=True)
        self.buyer = make_user("audit-page-buyer")
        self.mine = AuditEntry.objects.create(
            actor=self.staff,
            action=AuditEntry.Action.PRICE_FLAGGED,
            subject_label="Tomatoes",
            detail="₱100.00 / kg",
        )
        self.theirs = AuditEntry.objects.create(
            actor=self.other,
            action=AuditEntry.Action.ACCOUNT_SUSPENDED,
            subject_label="Suspended account",
            created_at=timezone.now() - timedelta(days=10),
        )

    def test_staff_can_read_the_log(self):
        self.client.force_login(self.staff)

        response = self.client.get(reverse("staff_audit"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Tomatoes")
        self.assertContains(response, "Suspended account")
        self.assertContains(response, "Price flagged")

    def test_a_buyer_is_refused(self):
        self.client.force_login(self.buyer)

        response = self.client.get(reverse("staff_audit"))

        self.assertEqual(response.status_code, 403)

    def test_filtering_by_action(self):
        self.client.force_login(self.staff)

        response = self.client.get(
            reverse("staff_audit"),
            {"action": AuditEntry.Action.PRICE_FLAGGED},
        )

        self.assertContains(response, "Tomatoes")
        self.assertNotContains(response, "Suspended account")

    def test_filtering_by_actor(self):
        self.client.force_login(self.staff)

        response = self.client.get(
            reverse("staff_audit"), {"actor": self.other.pk}
        )

        self.assertNotContains(response, "Tomatoes")
        self.assertContains(response, "Suspended account")

    def test_a_date_range_leaves_out_older_entries(self):
        self.client.force_login(self.staff)

        response = self.client.get(
            reverse("staff_audit"),
            {"from": (timezone.localdate() - timedelta(days=2)).isoformat()},
        )

        self.assertContains(response, "Tomatoes")
        self.assertNotContains(response, "Suspended account")

    def test_newest_first(self):
        self.client.force_login(self.staff)

        response = self.client.get(reverse("staff_audit"))

        self.assertEqual(
            list(response.context["entries"]),
            [self.mine, self.theirs],
        )

    def test_bulk_mutations_are_refused_too(self):
        with self.assertRaises(ValidationError):
            AuditEntry.objects.filter(pk=self.mine.pk).update(detail="rewritten")
        with self.assertRaises(ValidationError):
            AuditEntry.objects.bulk_update([self.mine], ["detail"])

    def test_the_snapshot_actor_label_is_used_on_the_page(self):
        entry = AuditEntry.objects.create(
            actor=self.staff,
            actor_label="Snapshot Name",
            action=AuditEntry.Action.ACCOUNT_UNLOCKED,
            subject_label="Unlocked",
        )
        self.client.force_login(self.staff)

        response = self.client.get(reverse("staff_audit"))

        self.assertContains(response, "Snapshot Name")
        self.assertNotContains(response, f"{entry.actor.profile.public_name}</td>")

    def test_a_huge_actor_filter_does_not_crash(self):
        self.client.force_login(self.staff)

        response = self.client.get(
            reverse("staff_audit"), {"actor": "1" * 5000}
        )

        self.assertEqual(response.status_code, 200)


@override_settings(STAFF_MFA_REQUIRED=False)
class AdminCommodityReportTests(TestCase):
    def setUp(self):
        self.staff = make_user(
            "report-staff", Profile.Role.FARMER, staff=True
        )
        self.officer = make_user(
            "report-officer", Profile.Role.MARKET_OFFICER, staff=True
        )
        self.buyer = make_user("report-buyer")
        tomato, _ = Category.objects.get_or_create(name="Tomato")
        mango, _ = Category.objects.get_or_create(name="Mango")
        self.tomato_listing = make_listing(
            self.staff, tomato, title="Tomatoes"
        )
        self.mango_listing = make_listing(self.staff, mango, title="Mangoes")
        self.raised = PriceFlag.objects.create(
            listing=self.tomato_listing,
            listing_title="Tomatoes",
            category_name="Tomato",
            price=Decimal("100.00"),
            unit="kg",
            flagged_by=self.staff,
        )
        self.settled = PriceFlag.objects.create(
            listing=self.mango_listing,
            listing_title="Mangoes",
            category_name="Mango",
            price=Decimal("80.00"),
            unit="kg",
            flagged_by=self.staff,
        )
        self.settled.status = PriceFlag.Status.CLEARED
        self.settled.resolved_by = self.officer
        self.settled.resolved_at = timezone.now()
        self.settled.save(
            update_fields=["status", "resolved_by", "resolved_at"]
        )

    def test_staff_see_entries_grouped_by_admin(self):
        self.client.force_login(self.staff)

        response = self.client.get(reverse("staff_admin_report"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Tomato")
        self.assertContains(response, "Mango")
        self.assertContains(response, self.staff.email)
        self.assertContains(response, self.officer.email)
        summary = {row["admin"].pk: row for row in response.context["summary"]}
        self.assertEqual(summary[self.staff.pk]["raised"], 2)
        self.assertEqual(summary[self.officer.pk]["settled"], 1)
        self.assertEqual(summary[self.staff.pk]["commodities"]["Tomato"], 1)

    def test_a_buyer_is_refused(self):
        self.client.force_login(self.buyer)

        response = self.client.get(reverse("staff_admin_report"))

        self.assertEqual(response.status_code, 403)

    def test_the_default_range_is_the_last_thirty_days(self):
        self.client.force_login(self.staff)

        response = self.client.get(reverse("staff_admin_report"))

        self.assertEqual(
            response.context["from_date"],
            (timezone.localdate() - timedelta(days=29)).isoformat(),
        )

    def test_a_date_range_leaves_out_older_entries(self):
        PriceFlag.objects.filter(pk=self.raised.pk).update(
            created_at=timezone.now() - timedelta(days=10)
        )
        self.client.force_login(self.staff)

        response = self.client.get(
            reverse("staff_admin_report"),
            {"from": (timezone.localdate() - timedelta(days=2)).isoformat()},
        )

        self.assertNotContains(response, ">Tomatoes<")
        self.assertContains(response, "Mango")

    def test_filtering_by_admin(self):
        self.client.force_login(self.staff)

        response = self.client.get(
            reverse("staff_admin_report"), {"actor": self.officer.pk}
        )

        summary = response.context["summary"]
        self.assertEqual([row["admin"] for row in summary], [self.officer])
        for row in response.context["rows"]:
            self.assertEqual(row["admin"], self.officer)


@override_settings(STAFF_MFA_REQUIRED=False)
class FarmerReportTests(TestCase):
    def setUp(self):
        self.farmer = make_user("farmer-report", Profile.Role.FARMER)
        self.staff = make_user("farmer-report-staff", staff=True)
        self.category = Category.objects.create(name="Farmer Report Produce")
        self.listing = make_listing(self.farmer, self.category)
        self.url = reverse("staff_user_report", args=[self.farmer.pk])

    def post(self, **dates):
        return self.client.post(
            self.url,
            {"from": dates.get("from", "2026-11-01"), "to": dates.get("to", "2026-12-31")},
        )

    def test_generate_stores_the_snapshot_figures(self):
        self.client.force_login(self.staff)

        response = self.post()

        from .models import FarmerReport

        self.assertEqual(response.status_code, 302)
        report = FarmerReport.objects.get()
        self.assertEqual(report.listings_count, 1)
        self.assertEqual(report.active_listings, 1)
        self.assertEqual(report.generated_by, self.staff)
        self.assertEqual(
            report.generated_by_label, self.staff.profile.public_name
        )

    def test_a_later_edit_does_not_restate_the_snapshot(self):
        from .models import FarmerReport

        self.client.force_login(self.staff)
        self.post()
        report = FarmerReport.objects.get()

        self.listing.price = Decimal("900.00")
        self.listing.save(update_fields=["price"])
        report.refresh_from_db()

        self.assertEqual(report.listings_count, 1)

    def test_a_second_generate_creates_a_second_row(self):
        from .models import FarmerReport

        self.client.force_login(self.staff)
        self.post()
        self.post()

        self.assertEqual(FarmerReport.objects.count(), 2)

    def test_a_buyer_target_is_refused(self):
        buyer = make_user("farmer-report-buyer")
        self.client.force_login(self.staff)

        response = self.client.post(
            reverse("staff_user_report", args=[buyer.pk])
        )

        self.assertEqual(response.status_code, 403)

    def test_a_missing_id_is_a_404(self):
        self.client.force_login(self.staff)

        response = self.client.get(
            reverse("staff_user_report", args=[999999])
        )

        self.assertEqual(response.status_code, 404)

    def test_older_listings_are_outside_the_range(self):
        from .models import FarmerReport

        old = make_listing(self.farmer, self.category, title="Old tomatoes")
        Listing.objects.filter(pk=old.pk).update(
            created_at=timezone.now() - timedelta(days=365)
        )
        self.client.force_login(self.staff)

        self.post(**{"from": "2026-11-01", "to": "2026-12-31"})

        self.assertEqual(FarmerReport.objects.get().listings_count, 1)

    def test_a_snapshot_cannot_be_changed_or_deleted(self):
        from .models import FarmerReport

        self.client.force_login(self.staff)
        self.post()
        report = FarmerReport.objects.get()

        with self.assertRaises(ValidationError):
            report.save()
        with self.assertRaises(ValidationError):
            report.delete()
        with self.assertRaises(ValidationError):
            FarmerReport.objects.all().delete()
        with self.assertRaises(ValidationError):
            FarmerReport.objects.filter(pk=report.pk).update(open_flags=99)
        with self.assertRaises(ValidationError):
            FarmerReport.objects.bulk_update([report], ["open_flags"])


@override_settings(STAFF_MFA_REQUIRED=False)
class StaffRouteGuardTests(TestCase):
    def setUp(self):
        self.buyer = make_user("sweep-buyer")
        self.farmer = make_user("sweep-farmer", Profile.Role.FARMER)
        self.category = Category.objects.create(name="Sweep Produce")
        self.listing = make_listing(self.farmer, self.category)
        self.report = Report.objects.create(
            reporter=self.buyer,
            subject_label="Sweep",
            message="A complaint.",
        )
        self.routes = [
            reverse("staff_monitor"),
            reverse("staff_prices"),
            reverse("staff_flags"),
            reverse("staff_analytics"),
            reverse("staff_audit"),
            reverse("staff_users"),
            reverse("staff_reports"),
            reverse("staff_admin_report"),
            reverse("staff_report_detail", args=[self.report.pk]),
            reverse("staff_user_status", args=[self.buyer.pk]),
            reverse("staff_user_role", args=[self.buyer.pk]),
            reverse("staff_user_pricing", args=[self.buyer.pk]),
            reverse("staff_user_unlock", args=[self.buyer.pk]),
            reverse("staff_user_report", args=[self.farmer.pk]),
        ]

    def test_an_anonymous_visitor_is_sent_to_the_admin_login(self):
        for url in self.routes:
            response = self.client.get(url)
            self.assertEqual(response.status_code, 302, url)
            self.assertTrue(
                response["Location"].startswith(reverse("admin:login")),
                url,
            )

    def test_a_buyer_is_refused(self):
        self.client.force_login(self.buyer)

        for url in self.routes:
            self.assertEqual(self.client.get(url).status_code, 403, url)


@override_settings(STAFF_MFA_REQUIRED=False)
class CapabilityMatrixTests(TestCase):
    market_pages = ("staff_prices", "staff_flags", "staff_analytics")
    staff_pages = (
        "staff_users",
        "staff_monitor",
        "staff_reports",
        "staff_audit",
    )

    def setUp(self):
        self.officer = make_user("matrix-officer", Profile.Role.MARKET_OFFICER)
        self.staff = make_user("matrix-staff", staff=True)
        self.buyer = make_user("matrix-buyer")

    def test_the_officer_holds_only_the_market_pages(self):
        self.client.force_login(self.officer)

        for name in self.market_pages:
            self.assertEqual(
                self.client.get(reverse(name)).status_code, 200, name
            )
        for name in self.staff_pages:
            self.assertEqual(
                self.client.get(reverse(name)).status_code, 403, name
            )

    def test_staff_holds_every_page(self):
        self.client.force_login(self.staff)

        for name in (*self.market_pages, *self.staff_pages):
            self.assertEqual(
                self.client.get(reverse(name)).status_code, 200, name
            )

    def test_a_buyer_holds_no_page(self):
        self.client.force_login(self.buyer)

        for name in (*self.market_pages, *self.staff_pages):
            self.assertEqual(
                self.client.get(reverse(name)).status_code, 403, name
            )

    def test_a_suspended_price_officer_loses_the_market_pages(self):
        self.officer.profile.pricing_suspended_at = timezone.now()
        self.officer.profile.save(update_fields=["pricing_suspended_at"])
        self.client.force_login(self.officer)

        for name in self.market_pages:
            self.assertEqual(
                self.client.get(reverse(name)).status_code, 403, name
            )

    def test_plain_staff_is_refused_the_superuser_actions(self):
        self.client.force_login(self.staff)

        for name in ("staff_user_create", "staff_user_pricing"):
            self.assertEqual(
                self.client.post(
                    reverse(name, args=[] if name == "staff_user_create" else [self.buyer.pk])
                ).status_code,
                403,
                name,
            )


@override_settings(STAFF_MFA_REQUIRED=False)
class StaffDashboardTests(TestCase):
    """The admin index is the dashboard: one queue, and the selected detail."""

    def setUp(self):
        self.staff = make_user("dash-staff", Profile.Role.FARMER, staff=True)
        self.farmer = make_user("dash-farmer", Profile.Role.FARMER)
        self.category = Category.objects.create(name="Dashboard Produce")
        self.listing = make_listing(
            self.farmer,
            self.category,
            title="Dashboard tomatoes",
            price=Decimal("300.00"),
        )
        self.flag = PriceFlag.objects.create(
            listing=self.listing,
            listing_title=self.listing.title,
            farmer=self.farmer,
            category_name=self.category.name,
            price=Decimal("300.00"),
            unit="kg",
            median_price=Decimal("100.00"),
            ratio=Decimal("3.00"),
            flagged_by=self.staff,
        )
        self.report = Report.objects.create(
            kind=Report.Kind.LISTING,
            reason=Report.Reason.FRAUD,
            reporter=self.farmer,
            listing=self.listing,
            subject_label=self.listing.title,
            message="The photos are not of this farm.",
        )
        self.client.force_login(self.staff)

    def test_the_admin_index_is_the_dashboard(self):
        response = self.client.get(reverse("admin:index"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Dashboard")
        self.assertContains(response, "Price flag")
        self.assertContains(response, "Complaint")
        self.assertContains(response, self.listing.title)

    def test_a_flag_shows_its_evidence(self):
        response = self.client.get(
            reverse("admin:index"), {"open": f"flag-{self.flag.pk}"}
        )

        self.assertContains(response, "Why this is in the queue")
        self.assertContains(response, "3.00×")
        self.assertContains(response, "Clear flag")

    def test_a_report_shows_its_message(self):
        response = self.client.get(
            reverse("admin:index"), {"open": f"report-{self.report.pk}"}
        )

        self.assertContains(response, self.report.message)
        self.assertContains(response, "Resolved")

    def test_a_chip_narrows_the_queue(self):
        response = self.client.get(reverse("admin:index"), {"kind": "flags"})

        self.assertContains(response, self.listing.title)
        self.assertNotContains(response, self.report.message)

    def test_an_unknown_selection_falls_back_to_the_first_item(self):
        response = self.client.get(
            reverse("admin:index"), {"open": "flag-999999"}
        )

        self.assertEqual(response.status_code, 200)
        # The newest open item is selected when the named one is not there.
        self.assertContains(response, "What to do next")

    def test_the_dashboard_stays_inside_its_query_budget(self):
        from .dashboard import dashboard_callback

        request = RequestFactory().get(reverse("admin:index"))
        request.user = self.staff

        with self.assertNumQueries(5):
            dashboard_callback(request, {})

    def test_clearing_a_flag_returns_to_the_dashboard(self):
        response = self.client.post(
            reverse("staff_flag_resolve", args=[self.flag.pk]),
            {"outcome": PriceFlag.Status.CLEARED, "next": "dashboard"},
        )

        self.flag.refresh_from_db()
        self.assertEqual(self.flag.status, PriceFlag.Status.CLEARED)
        self.assertRedirects(response, reverse("admin:index"))

    def test_a_flag_action_without_next_returns_to_the_queue(self):
        response = self.client.post(
            reverse("staff_flag_resolve", args=[self.flag.pk]),
            {"outcome": PriceFlag.Status.CLEARED},
        )

        self.assertRedirects(response, reverse("staff_flags"))


@override_settings(STAFF_MFA_REQUIRED=False)
class SidebarBadgeTests(TestCase):
    def setUp(self):
        from . import navigation

        self.navigation = navigation
        self.staff = make_user("badge-staff", Profile.Role.FARMER, staff=True)
        self.farmer = make_user("badge-farmer", Profile.Role.FARMER)
        self.category = Category.objects.create(name="Badge Produce")
        self.listing = make_listing(self.farmer, self.category)
        self.request = RequestFactory().get("/")

    def test_a_badge_hides_when_the_queue_is_empty(self):
        self.request.user = self.staff

        self.assertEqual(self.navigation.open_flag_badge(self.request), "")
        self.assertEqual(self.navigation.open_report_badge(self.request), "")

    def test_a_badge_counts_the_open_items(self):
        Report.objects.create(
            kind=Report.Kind.LISTING,
            reporter=self.farmer,
            listing=self.listing,
            subject_label=self.listing.title,
            message="Something is wrong.",
        )
        self.request.user = self.staff

        self.assertEqual(self.navigation.open_report_badge(self.request), 1)

    def test_a_badge_is_empty_for_an_account_that_cannot_use_the_queue(self):
        staff = make_user("badge-unused", staff=True)
        buyer = make_user("badge-buyer")
        Report.objects.create(
            kind=Report.Kind.OTHER,
            reporter=self.farmer,
            subject_label="General report",
            message="Something is wrong.",
        )
        self.request.user = staff
        self.assertEqual(self.navigation.open_report_badge(self.request), 1)

        self.request.user = buyer
        self.assertEqual(self.navigation.open_report_badge(self.request), "")

    def test_the_environment_label_names_a_local_run(self):
        self.request.user = self.staff

        with override_settings(DEBUG=True):
            self.assertEqual(
                self.navigation.environment_callback(self.request)[0], "Local"
            )
        self.assertEqual(
            self.navigation.environment_callback(self.request)[0], "Production"
        )


class SidebarNavigationTests(SimpleTestCase):
    def test_every_sidebar_link_reverses(self):
        for group in settings.UNFOLD["SIDEBAR"]["navigation"]:
            for item in group["items"]:
                with self.subTest(item=item["title"]):
                    self.assertTrue(str(item["link"]).startswith("/"))

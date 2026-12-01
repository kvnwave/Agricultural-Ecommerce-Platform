from decimal import Decimal

from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from accounts.models import Profile, User
from chat.models import Conversation, Offer
from listings.models import Category, Listing
from orders.models import Order

from . import views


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

    def test_a_signed_in_non_staff_visitor_is_sent_to_the_admin_login(self):
        self.client.force_login(self.buyer)

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse("admin:login"), response.url)

    def test_the_staff_link_shows_only_for_staff(self):
        self.client.force_login(self.buyer)
        self.assertNotContains(self.client.get(reverse("listings")), self.url)

        self.client.force_login(self.staff)
        self.assertContains(self.client.get(reverse("listings")), self.url)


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

from datetime import timedelta
from decimal import Decimal

from django.contrib import admin as django_admin
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.models import Profile, User
from chat.models import Conversation, Message, Offer
from listings.models import Category, Listing
from orders.models import Order
from reviews.models import Review


def make_user(username, role):
    user = User.objects.create_user(
        username,
        email=f"{username}@example.com",
        password="temporary-pass-1",
    )
    user.profile.role = role
    user.profile.save(update_fields=["role"])
    return user


def make_listing(farmer):
    category, _ = Category.objects.get_or_create(name="Tomato")
    return Listing.objects.create(
        available_on="2026-12-01",
        farmer=farmer,
        category=category,
        title="Tomatoes",
        description="Sun-ripened tomatoes.",
        price="10.00",
        unit=Listing.Unit.KILOGRAM,
        stock_quantity=5,
        status=Listing.Status.ACTIVE,
    )


class OrderRecordTests(TestCase):
    """Accepting an offer is what turns a negotiation into a deal."""

    def setUp(self):
        self.farmer = make_user("farmer", Profile.Role.FARMER)
        self.buyer = make_user("buyer", Profile.Role.BUYER)
        self.listing = make_listing(self.farmer)
        self.conversation = Conversation.objects.create(
            listing=self.listing,
            listing_title=self.listing.title,
            buyer=self.buyer,
            farmer=self.farmer,
        )
        self.offer = self.make_offer()

    def make_offer(self, quantity=Decimal("5.00")):
        return Offer.objects.create(
            conversation=self.conversation,
            buyer=self.buyer,
            unit_price=Decimal("8.00"),
            unit="kg",
            quantity=quantity,
            listing_price=self.listing.price,
        )

    def respond_url(self, offer):
        return reverse(
            "chat_offer_respond",
            args=[self.conversation.public_id, offer.public_id],
        )

    def accept(self, offer):
        self.client.force_login(self.farmer)
        with self.captureOnCommitCallbacks(execute=True):
            return self.client.post(
                self.respond_url(offer), {"action": "accept"}
            )

    def test_accepting_records_the_deal_with_snapshots(self):
        self.accept(self.offer)

        order = Order.objects.get(offer=self.offer)
        self.assertEqual(order.buyer, self.buyer)
        self.assertEqual(order.farmer, self.farmer)
        self.assertEqual(order.listing, self.listing)
        self.assertEqual(order.listing_title, "Tomatoes")
        self.assertEqual(order.quantity, Decimal("5.00"))
        self.assertEqual(order.unit, "kg")
        self.assertEqual(order.unit_price, Decimal("8.00"))
        self.assertEqual(order.total, Decimal("40.00"))

    def test_declining_records_nothing(self):
        self.client.force_login(self.farmer)

        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(self.respond_url(self.offer), {"action": "decline"})

        self.assertFalse(Order.objects.exists())

    def test_a_replayed_accept_keeps_one_order(self):
        self.accept(self.offer)

        self.client.post(self.respond_url(self.offer), {"action": "accept"})

        self.assertEqual(Order.objects.count(), 1)

    def test_a_legacy_offer_without_quantity_records_nothing(self):
        # Only one offer may wait per conversation, so settle the first.
        self.offer.status = Offer.Status.DECLINED
        self.offer.decided_at = timezone.now()
        self.offer.save(update_fields=["status", "decided_at"])
        legacy = self.make_offer(quantity=None)

        self.accept(legacy)

        legacy.refresh_from_db()
        self.assertEqual(legacy.status, Offer.Status.ACCEPTED)
        self.assertFalse(Order.objects.exists())

    def test_accepting_leaves_the_deal_open_until_both_reviews(self):
        """The p.8 rule governs: acceptance records, reviews complete."""

        self.accept(self.offer)

        order = Order.objects.get(offer=self.offer)
        self.assertEqual(order.status, Order.Status.AGREED)
        self.assertFalse(order.is_completed)

    def test_deleting_the_listing_keeps_the_deal(self):
        self.accept(self.offer)
        order = Order.objects.get(offer=self.offer)

        self.listing.delete()

        order.refresh_from_db()
        self.assertIsNone(order.listing)
        self.assertEqual(order.listing_title, "Tomatoes")
        self.assertEqual(order.total, Decimal("40.00"))


class OrderAdminTests(TestCase):
    def test_a_deal_is_not_deletable_in_the_admin(self):
        model_admin = django_admin.site._registry[Order]

        self.assertFalse(model_admin.has_delete_permission(None))


class ProfileSalesTabTests(TestCase):
    """A farmer reads their own deals on their profile, not only off it."""

    def setUp(self):
        self.farmer = make_user("farmer", Profile.Role.FARMER)
        self.buyer = make_user("buyer", Profile.Role.BUYER)

    def deal(self):
        listing = make_listing(self.farmer)
        conversation = Conversation.objects.create(
            listing=listing,
            listing_title=listing.title,
            buyer=self.buyer,
            farmer=self.farmer,
        )
        offer = Offer.objects.create(
            conversation=conversation,
            buyer=self.buyer,
            unit_price=Decimal("8.00"),
            unit="kg",
            quantity=Decimal("5.00"),
            status=Offer.Status.ACCEPTED,
            decided_at=timezone.now(),
        )
        return Order.record(offer)

    def test_the_farmer_sees_a_sales_tab_with_income(self):
        self.deal()
        self.client.force_login(self.farmer)

        response = self.client.get(reverse("profile"), {"tab": "sales"})

        self.assertContains(response, "?tab=sales")
        self.assertContains(response, "Income")
        self.assertContains(response, "₱40.00")
        self.assertContains(response, self.buyer.profile.public_name)

    def test_the_profile_tab_and_the_sales_page_share_their_figures(self):
        self.deal()
        self.client.force_login(self.farmer)

        profile = self.client.get(reverse("profile"), {"tab": "sales"})
        page = self.client.get(reverse("farmer_sales"))

        self.assertEqual(profile.context["income"], page.context["income"])
        self.assertEqual(
            profile.context["sales_count"], page.context["page_obj"].paginator.count
        )

    def test_a_buyer_has_no_sales_tab(self):
        self.client.force_login(self.buyer)

        response = self.client.get(reverse("profile"))

        self.assertNotContains(response, "?tab=sales")

    def test_a_buyer_asking_for_sales_lands_on_listings(self):
        self.client.force_login(self.buyer)

        response = self.client.get(reverse("profile"), {"tab": "sales"})

        self.assertEqual(response.context["tab"], "listings")

    def test_the_public_shopfront_shows_no_sales(self):
        self.deal()
        self.client.force_login(self.buyer)

        response = self.client.get(
            reverse("farmer_profile", args=[self.farmer.username])
        )

        self.assertNotContains(response, "?tab=sales")


class SalesPageTests(TestCase):
    """The farmer's sales page reads the deals their offers produced."""

    def setUp(self):
        self.farmer = make_user("farmer", Profile.Role.FARMER)
        self.buyer = make_user("buyer", Profile.Role.BUYER)
        self.url = reverse("farmer_sales")

    def deal(
        self,
        farmer=None,
        buyer=None,
        title="Tomatoes",
        quantity=Decimal("5.00"),
        price=Decimal("8.00"),
    ):
        farmer = farmer or self.farmer
        buyer = buyer or self.buyer
        listing = make_listing(farmer)
        listing.title = title
        listing.price = price
        listing.save(update_fields=["title", "price"])
        conversation = Conversation.objects.create(
            listing=listing,
            listing_title=title,
            buyer=buyer,
            farmer=farmer,
        )
        offer = Offer.objects.create(
            conversation=conversation,
            buyer=buyer,
            unit_price=price,
            unit="kg",
            quantity=quantity,
            status=Offer.Status.ACCEPTED,
            decided_at=timezone.now(),
        )
        return Order.record(offer)

    def review_both_sides(self, offer):
        Review.objects.create(
            offer=offer,
            reviewer=offer.buyer,
            reviewee=offer.conversation.farmer,
            role=Review.Role.SELLER,
            rating=5,
        )
        Review.objects.create(
            offer=offer,
            reviewer=offer.conversation.farmer,
            reviewee=offer.buyer,
            role=Review.Role.BUYER,
            rating=5,
        )

    def test_the_farmer_sees_the_deal_and_income(self):
        self.deal()
        self.client.force_login(self.farmer)

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Tomatoes")
        self.assertContains(response, "₱40.00")
        self.assertContains(response, "5 kg at ₱8.00")

    def test_another_farmers_deal_is_hidden(self):
        other_farmer = make_user("other", Profile.Role.FARMER)
        other_buyer = make_user("other-buyer", Profile.Role.BUYER)
        self.deal(farmer=other_farmer, buyer=other_buyer, title="Carrots")
        self.client.force_login(self.farmer)

        response = self.client.get(self.url)

        self.assertNotContains(response, "Carrots")
        self.assertContains(response, "No sales yet")

    def test_a_buyer_cannot_open_the_sales_page(self):
        self.client.force_login(self.buyer)

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 403)

    def test_anonymous_visitors_are_sent_to_login(self):
        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse("account_login"), response.url)

    def test_no_deals_shows_the_empty_state(self):
        self.client.force_login(self.farmer)

        response = self.client.get(self.url)

        self.assertContains(response, "No sales yet")

    def test_completed_and_semi_completed_deals_are_told_apart(self):
        done = self.deal(title="Tomatoes")
        self.review_both_sides(done.offer)
        stale = self.deal(title="Squash")
        Order.objects.filter(pk=stale.pk).update(
            created_at=timezone.now() - timedelta(days=8)
        )
        self.client.force_login(self.farmer)

        response = self.client.get(self.url)

        self.assertContains(response, "Completed")
        self.assertContains(response, "Semi-completed")
        # Both deals are settled, so both count toward income.
        self.assertContains(response, "₱80.00")

    def test_an_unreviewed_deal_does_not_count_as_income(self):
        self.deal()
        self.client.force_login(self.farmer)

        response = self.client.get(self.url)

        self.assertContains(response, "₱0.00")
        self.assertContains(response, "In progress")


class BuyerOrdersTests(TestCase):
    """The buyer's purchase history, a tab on the profile."""

    def setUp(self):
        self.farmer = make_user("farmer", Profile.Role.FARMER)
        self.buyer = make_user("buyer", Profile.Role.BUYER)
        self.url = reverse("profile") + "?tab=orders"

    def deal(self, buyer=None, farmer=None, title="Tomatoes", price=Decimal("8.00")):
        buyer = buyer or self.buyer
        farmer = farmer or self.farmer
        listing = make_listing(farmer)
        listing.title = title
        listing.price = price
        listing.save(update_fields=["title", "price"])
        conversation = Conversation.objects.create(
            listing=listing,
            listing_title=title,
            buyer=buyer,
            farmer=farmer,
        )
        offer = Offer.objects.create(
            conversation=conversation,
            buyer=buyer,
            unit_price=price,
            unit="kg",
            quantity=Decimal("5.00"),
            status=Offer.Status.ACCEPTED,
            decided_at=timezone.now(),
        )
        return Order.record(offer)

    def test_the_old_page_redirects_to_the_profile_tab(self):
        self.client.force_login(self.buyer)

        response = self.client.get(reverse("buyer_orders"))

        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, self.url)

    def test_the_buyer_sees_the_deal(self):
        self.deal()
        self.client.force_login(self.buyer)

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["tab"], "orders")
        self.assertContains(response, "Tomatoes")
        self.assertContains(response, "₱40.00")
        self.assertContains(response, "5 kg at ₱8.00")

    def test_another_buyers_deal_is_hidden(self):
        other_buyer = make_user("other-buyer", Profile.Role.BUYER)
        self.deal(buyer=other_buyer, title="Carrots")
        self.client.force_login(self.buyer)

        response = self.client.get(self.url)

        self.assertNotContains(response, "Carrots")
        self.assertContains(response, "No orders yet")

    def test_anonymous_visitors_are_sent_to_login(self):
        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse("account_login"), response.url)

    def test_a_farmer_gets_the_listings_tab_instead(self):
        self.client.force_login(self.farmer)

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["tab"], "listings")
        self.assertNotContains(response, "No orders yet")

    def test_an_unreviewed_deal_is_not_spent_yet(self):
        self.deal()
        self.client.force_login(self.buyer)

        response = self.client.get(self.url)

        self.assertContains(response, "₱0.00")
        self.assertContains(response, "In progress")

    def test_the_orders_tab_shows_for_buyers_only(self):
        self.client.force_login(self.buyer)
        self.assertContains(self.client.get(reverse("profile")), "?tab=orders")

        self.client.force_login(self.farmer)
        self.assertNotContains(self.client.get(reverse("profile")), "?tab=orders")

    def test_a_farmer_keeps_the_orders_from_before_the_role_change(self):
        """Switching to farmer must not hide a purchase history."""

        self.deal(title="Old Tomatoes")
        self.buyer.profile.role = Profile.Role.FARMER
        self.buyer.profile.save(update_fields=["role"])
        self.client.force_login(self.buyer)

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["tab"], "orders")
        self.assertContains(response, "Old Tomatoes")
        self.assertContains(self.client.get(reverse("profile")), "?tab=orders")

    def test_the_nav_no_longer_carries_an_orders_link(self):
        self.client.force_login(self.buyer)

        response = self.client.get(reverse("listings"))

        self.assertNotContains(response, reverse("buyer_orders"))


class OrderStatusTests(TestCase):
    """Both reviews complete a deal; seven quiet days leave it semi-completed."""

    def setUp(self):
        self.farmer = make_user("farmer", Profile.Role.FARMER)
        self.buyer = make_user("buyer", Profile.Role.BUYER)
        self.listing = make_listing(self.farmer)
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

    def review(self, reviewer, reviewee, role):
        return Review.objects.create(
            offer=self.offer,
            reviewer=reviewer,
            reviewee=reviewee,
            role=role,
            rating=5,
        )

    def review_both_sides(self):
        self.review(self.buyer, self.farmer, Review.Role.SELLER)
        self.review(self.farmer, self.buyer, Review.Role.BUYER)

    def age(self, days):
        Order.objects.filter(pk=self.order.pk).update(
            created_at=timezone.now() - timedelta(days=days)
        )
        self.order.refresh_from_db()

    def test_an_accepted_deal_prompts_both_sides_to_review(self):
        url = reverse("chat_thread", args=[self.conversation.public_id])

        for user in (self.buyer, self.farmer):
            self.client.force_login(user)
            response = self.client.get(url)
            self.assertContains(response, "Offer accepted — leave a review")

    def test_a_fresh_deal_is_agreed(self):
        self.assertEqual(self.order.status, Order.Status.AGREED)

    def test_one_review_leaves_it_agreed(self):
        self.review(self.buyer, self.farmer, Review.Role.SELLER)

        self.assertFalse(self.order.is_completed)
        self.assertEqual(self.order.status, Order.Status.AGREED)

    def test_both_reviews_complete_it(self):
        self.review_both_sides()

        self.assertTrue(self.order.is_completed)
        self.assertEqual(self.order.status, Order.Status.COMPLETED)

    def test_seven_quiet_days_make_it_semi_completed(self):
        self.age(7)

        self.assertEqual(self.order.status, Order.Status.SEMI_COMPLETED)

    def test_a_message_after_acceptance_does_not_stop_the_clock(self):
        """Chatter is not settlement: only a review moves the deal."""

        Message.objects.create(
            conversation=self.conversation,
            sender=self.buyer,
            body="Is it still available?",
        )
        self.age(9)

        self.assertEqual(self.order.status, Order.Status.SEMI_COMPLETED)

    def test_six_quiet_days_are_still_agreed(self):
        self.age(6)

        self.assertEqual(self.order.status, Order.Status.AGREED)

    def test_one_review_after_seven_days_is_semi_completed(self):
        self.review(self.buyer, self.farmer, Review.Role.SELLER)
        self.age(9)

        self.assertEqual(self.order.status, Order.Status.SEMI_COMPLETED)

    def test_a_late_second_review_still_completes_the_deal(self):
        self.review(self.buyer, self.farmer, Review.Role.SELLER)
        self.age(9)

        self.review(self.farmer, self.buyer, Review.Role.BUYER)

        self.assertEqual(self.order.status, Order.Status.COMPLETED)

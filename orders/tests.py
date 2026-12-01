from datetime import timedelta
from decimal import Decimal

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.models import Profile, User
from chat.models import Conversation, Offer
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

    def test_deleting_the_listing_keeps_the_deal(self):
        self.accept(self.offer)
        order = Order.objects.get(offer=self.offer)

        self.listing.delete()

        order.refresh_from_db()
        self.assertIsNone(order.listing)
        self.assertEqual(order.listing_title, "Tomatoes")
        self.assertEqual(order.total, Decimal("40.00"))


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

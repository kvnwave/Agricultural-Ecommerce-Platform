from decimal import Decimal
from unittest import mock

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from accounts.models import Profile
from chat.models import Conversation, Offer
from listings.models import Category, Listing

from .models import Review

User = get_user_model()


def create_user(username, role):
    user = User.objects.create_user(
        username,
        email=f"{username}@example.com",
        password="temporary-pass-1",
    )
    user.profile.role = role
    user.profile.save(update_fields=["role"])
    return user


class ReviewTests(TestCase):
    def setUp(self):
        self.farmer = create_user("farmer", Profile.Role.FARMER)
        self.buyer = create_user("buyer", Profile.Role.BUYER)
        self.stranger = create_user("stranger", Profile.Role.BUYER)
        self.category, _ = Category.objects.get_or_create(name="Tomato")
        self.deal = self.make_deal(self.buyer, self.farmer, "Tomatoes")
        self.url = reverse("review_create", args=[self.deal.public_id])
        self.thread_url = reverse(
            "chat_thread", args=[self.deal.conversation.public_id]
        )

    def make_deal(self, buyer, farmer, title):
        listing = Listing.objects.create(
            available_on="2026-12-01",
            farmer=farmer,
            category=self.category,
            title=title,
            description="Sun-ripened tomatoes.",
            price=Decimal("10.00"),
            unit=Listing.Unit.KILOGRAM,
            stock_quantity=5,
            status=Listing.Status.ACTIVE,
        )
        conversation = Conversation.objects.create(
            listing=listing,
            listing_title=listing.title,
            buyer=buyer,
            farmer=farmer,
        )
        return Offer.objects.create(
            conversation=conversation,
            buyer=buyer,
            unit_price=Decimal("8.00"),
            unit=Listing.Unit.KILOGRAM,
            listing_price=Decimal("10.00"),
            status=Offer.Status.ACCEPTED,
            decided_by=farmer,
        )

    def review(self, deal, reviewer, reviewee, role, rating=5):
        return Review.objects.create(
            offer=deal,
            reviewer=reviewer,
            reviewee=reviewee,
            role=role,
            rating=rating,
        )

    def test_buyer_reviews_the_seller(self):
        self.client.force_login(self.buyer)

        response = self.client.post(
            self.url,
            {"rating": "5", "body": "Great produce."},
        )

        self.assertRedirects(response, self.thread_url)
        review = Review.objects.get()
        self.assertEqual(review.reviewer, self.buyer)
        self.assertEqual(review.reviewee, self.farmer)
        self.assertEqual(review.role, Review.Role.SELLER)
        self.assertEqual(review.rating, 5)
        self.assertEqual(review.body, "Great produce.")

    def test_farmer_reviews_the_buyer(self):
        self.client.force_login(self.farmer)

        self.client.post(self.url, {"rating": "4"})

        review = Review.objects.get()
        self.assertEqual(review.reviewee, self.buyer)
        self.assertEqual(review.role, Review.Role.BUYER)

    def test_offer_must_be_accepted(self):
        Offer.objects.filter(pk=self.deal.pk).update(status=Offer.Status.PENDING)
        self.client.force_login(self.buyer)

        response = self.client.post(self.url, {"rating": "5"})

        self.assertRedirects(response, self.thread_url)
        self.assertFalse(Review.objects.exists())

    def test_one_review_per_side(self):
        self.review(
            self.deal, self.buyer, self.farmer, Review.Role.SELLER, rating=3
        )
        self.client.force_login(self.buyer)

        response = self.client.post(self.url, {"rating": "1"})

        self.assertRedirects(response, self.thread_url)
        self.assertEqual(Review.objects.count(), 1)
        self.assertEqual(Review.objects.get().rating, 3)

    def test_strangers_get_a_404(self):
        self.client.force_login(self.stranger)

        self.assertEqual(self.client.get(self.url).status_code, 404)

    def test_login_required(self):
        response = self.client.get(self.url)

        self.assertRedirects(
            response,
            f"{reverse('account_login')}?next={self.url}",
        )

    def test_form_renders_for_the_buyer(self):
        self.client.force_login(self.buyer)

        response = self.client.get(self.url)

        self.assertContains(response, "How was your deal?")
        self.assertContains(response, "Post review")

    def test_profile_shows_the_average_and_count(self):
        other_buyer = create_user("buyer2", Profile.Role.BUYER)
        second = self.make_deal(other_buyer, self.farmer, "Peppers")
        self.review(
            self.deal, self.buyer, self.farmer, Review.Role.SELLER, rating=5
        )
        self.review(
            second, other_buyer, self.farmer, Review.Role.SELLER, rating=4
        )

        response = self.client.get(
            reverse("farmer_profile", args=[self.farmer.username])
        )

        self.assertContains(response, "4.5")
        self.assertContains(response, "2 reviews")
        # Rated as a seller only, so no role heading is printed.
        self.assertNotContains(response, "As a seller")

    def test_rating_of_each_role_is_kept_apart(self):
        other_buyer = create_user("buyer2", Profile.Role.BUYER)
        second = self.make_deal(other_buyer, self.farmer, "Peppers")
        self.review(
            self.deal, self.buyer, self.farmer, Review.Role.SELLER, rating=5
        )
        self.review(
            second, other_buyer, self.farmer, Review.Role.BUYER, rating=3
        )

        response = self.client.get(
            reverse("farmer_profile", args=[self.farmer.username])
        )

        # The shopfront header summarises the role this page represents.
        self.assertContains(response, "5.0")
        # Both headings exist because this person has reviews in both roles.
        self.assertContains(response, "As a seller")
        self.assertContains(response, "As a buyer")

    def test_buyer_turned_farmer_keeps_both_sections(self):
        farmer2 = create_user("farmer2", Profile.Role.FARMER)
        duel = create_user("duel", Profile.Role.BUYER)
        buyer_deal = self.make_deal(duel, farmer2, "Greens")
        duel.profile.role = Profile.Role.FARMER
        duel.profile.save(update_fields=["role"])
        seller_deal = self.make_deal(self.buyer, duel, "Roots")
        self.review(
            buyer_deal, farmer2, duel, Review.Role.BUYER, rating=4
        )
        self.review(
            seller_deal, self.buyer, duel, Review.Role.SELLER, rating=5
        )

        response = self.client.get(
            reverse("farmer_profile", args=[duel.username])
        )

        self.assertContains(response, "As a seller")
        self.assertContains(response, "As a buyer")

    def test_a_single_role_needs_no_role_heading(self):
        self.review(
            self.deal, self.buyer, self.farmer, Review.Role.SELLER, rating=5
        )

        response = self.client.get(
            reverse("farmer_profile", args=[self.farmer.username])
        )

        self.assertContains(response, "Buyer #2")
        self.assertNotContains(response, "As a seller")
        self.assertNotContains(response, "As a buyer")

    def test_owner_profile_shows_the_buyer_section(self):
        farmer2 = create_user("farmer2", Profile.Role.FARMER)
        deal = self.make_deal(self.buyer, farmer2, "Greens")
        self.review(deal, farmer2, self.buyer, Review.Role.BUYER, rating=4)
        self.client.force_login(self.buyer)

        response = self.client.get(
            reverse("profile"), {"tab": "reviews", "rrole": "buyer"}
        )

        # One section only, so the role is carried by the tab, not a heading.
        self.assertNotContains(response, "As a buyer")
        self.assertEqual(response.context["review_role"], Review.Role.BUYER)

    def test_role_for_rejects_a_bystander(self):
        with self.assertRaises(ValueError):
            Review.role_for(self.deal, self.stranger)

    def test_an_unexpected_role_is_a_refusal_not_a_crash(self):
        self.client.force_login(self.buyer)

        with mock.patch(
            "reviews.views.Review.role_for", side_effect=ValueError("no party")
        ):
            get_response = self.client.get(self.url)
            post_response = self.client.post(self.url, {"rating": "5"})

        self.assertEqual(get_response.status_code, 404)
        self.assertEqual(post_response.status_code, 404)
        self.assertFalse(Review.objects.exists())

    def test_a_seller_with_only_buyer_reviews_names_the_empty_section(self):
        farmer2 = create_user("farmer2", Profile.Role.FARMER)
        deal = self.make_deal(self.buyer, farmer2, "Greens")
        self.review(deal, farmer2, self.buyer, Review.Role.BUYER, rating=4)
        self.buyer.profile.role = Profile.Role.FARMER
        self.buyer.profile.save(update_fields=["role"])

        response = self.client.get(
            reverse("farmer_profile", args=[self.buyer.username]),
            {"tab": "reviews"},
        )

        self.assertContains(response, "As a buyer · 1")
        self.assertContains(response, "No seller reviews yet.")
        self.assertNotContains(response, "This seller has no reviews yet.")

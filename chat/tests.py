import uuid
from decimal import Decimal
from unittest import mock

from asgiref.sync import sync_to_async
from channels.db import database_sync_to_async
from channels.routing import URLRouter
from channels.testing import WebsocketCommunicator
from django.contrib import admin as django_admin
from django.contrib.auth.models import AnonymousUser
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.test import TestCase, TransactionTestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from accounts.models import Profile, User
from listings.models import Category, Listing
from listings.tests import create_farmer
from notifications.models import Notification, NotificationDelivery

from .models import ContactEvent, Conversation, Message, Offer
from .routing import websocket_urlpatterns


def create_buyer(username="buyer"):
    user = User.objects.create_user(
        username,
        email=f"{username}@example.com",
        password="temporary-pass-1",
    )
    user.profile.role = Profile.Role.BUYER
    user.profile.save(update_fields=["role"])
    return user


def create_listing(farmer, title="Tomatoes", status=Listing.Status.ACTIVE):
    category, _ = Category.objects.get_or_create(name="Tomato")
    return Listing.objects.create(
        available_on="2026-12-01",
        farmer=farmer,
        category=category,
        title=title,
        description="Sun-ripened tomatoes.",
        price="10.00",
        unit=Listing.Unit.KILOGRAM,
        stock_quantity=5,
        status=status,
    )


def create_conversation(listing, buyer):
    return Conversation.objects.create(
        listing=listing,
        listing_title=listing.title,
        buyer=buyer,
        farmer=listing.farmer,
    )


class ConversationModelTests(TestCase):
    def setUp(self):
        self.farmer = create_farmer("farmer")
        self.buyer = create_buyer("buyer")
        self.listing = create_listing(self.farmer)
        self.conversation = create_conversation(self.listing, self.buyer)

    def test_duplicate_conversation_for_same_listing_and_buyer_is_rejected(self):
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                create_conversation(self.listing, self.buyer)

    def test_buyer_cannot_be_the_farmer(self):
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Conversation.objects.create(
                    listing=self.listing,
                    listing_title=self.listing.title,
                    buyer=self.farmer,
                    farmer=self.farmer,
                )

    def test_deleting_listing_keeps_the_conversation(self):
        self.listing.delete()

        conversation = Conversation.objects.get(pk=self.conversation.pk)
        self.assertIsNone(conversation.listing)
        self.assertEqual(conversation.listing_title, "Tomatoes")

    def test_deleting_conversation_deletes_its_messages(self):
        Message.objects.create(
            conversation=self.conversation,
            sender=self.buyer,
            body="hello",
        )

        self.conversation.delete()

        self.assertEqual(Message.objects.count(), 0)


class ContactEventTests(TestCase):
    """The inquiry is logged apart from the thread it opens."""

    def setUp(self):
        self.farmer = create_farmer("farmer")
        self.buyer = create_buyer("buyer")
        self.listing = create_listing(self.farmer)

    def start(self, listing=None):
        self.client.force_login(self.buyer)
        return self.client.post(
            reverse("chat_start", args=[(listing or self.listing).public_id])
        )

    def test_opening_a_thread_logs_the_contact(self):
        self.start()

        event = ContactEvent.objects.get()
        self.assertEqual(event.buyer, self.buyer)
        self.assertEqual(event.farmer, self.farmer)
        self.assertEqual(event.listing, self.listing)
        self.assertEqual(event.listing_public_id, self.listing.public_id)
        self.assertEqual(event.listing_title, "Tomatoes")
        self.assertEqual(event.conversation, Conversation.objects.get())
        self.assertIsNotNone(event.created_at)

    def test_reopening_the_thread_logs_one_contact(self):
        self.start()
        self.start()

        self.assertEqual(ContactEvent.objects.count(), 1)

    def test_a_sold_out_listing_still_logs_the_contact(self):
        """A sold-out listing stays browsable, so the inquiry stays allowed."""

        sold_out = Listing.objects.create(
            available_on="2026-12-01",
            farmer=self.farmer,
            category=self.listing.category,
            title="Sold squash",
            description="All gone.",
            price="10.00",
            unit=Listing.Unit.KILOGRAM,
            stock_quantity=0,
            status=Listing.Status.SOLD_OUT,
            sold_out_at=timezone.now(),
        )

        self.start(sold_out)

        self.assertEqual(ContactEvent.objects.get().listing, sold_out)

    def test_deleting_the_listing_keeps_the_contact_evidence(self):
        self.start()
        self.listing.delete()

        event = ContactEvent.objects.get()
        self.assertIsNone(event.listing)
        self.assertEqual(event.listing_public_id, self.listing.public_id)

    def test_a_rejected_contact_logs_nothing(self):
        self.client.force_login(self.farmer)

        self.client.post(
            reverse("chat_start", args=[self.listing.public_id])
        )

        self.assertFalse(ContactEvent.objects.exists())

    def test_a_logged_contact_cannot_be_deleted(self):
        self.start()
        event = ContactEvent.objects.get()

        with self.assertRaises(ValidationError):
            event.delete()
        with self.assertRaises(ValidationError):
            ContactEvent.objects.all().delete()

        self.assertTrue(ContactEvent.objects.filter(pk=event.pk).exists())

    def test_a_logged_contact_cannot_be_edited(self):
        self.start()
        event = ContactEvent.objects.get()
        event.listing_title = "Something else"

        with self.assertRaises(ValidationError):
            event.save()

        event.refresh_from_db()
        self.assertEqual(event.listing_title, "Tomatoes")


class ContactAdminTests(TestCase):
    """The transcript is evidence, so the admin offers no way out of it."""

    def test_the_contact_log_and_thread_are_not_deletable(self):
        for model in (ContactEvent, Conversation, Message, Offer):
            model_admin = django_admin.site._registry[model]
            self.assertFalse(
                model_admin.has_delete_permission(None),
                f"{model.__name__} is deletable in the admin",
            )


class ChatViewTests(TestCase):
    def setUp(self):
        self.farmer = create_farmer("farmer")
        self.buyer = create_buyer("buyer")
        self.stranger = create_buyer("stranger")
        self.listing = create_listing(self.farmer)
        self.detail_url = reverse("listing_detail", args=[self.listing.public_id])

    def test_inbox_requires_login(self):
        response = self.client.get(reverse("chat"))

        self.assertRedirects(
            response,
            f"{reverse('account_login')}?next={reverse('chat')}",
        )

    def test_chat_start_requires_login(self):
        response = self.client.post(
            reverse("chat_start", args=[self.listing.public_id])
        )

        self.assertRedirects(
            response,
            f"{reverse('account_login')}?next="
            f"{reverse('chat_start', args=[self.listing.public_id])}",
        )

    def test_chat_start_rejects_get(self):
        self.client.force_login(self.buyer)

        response = self.client.get(
            reverse("chat_start", args=[self.listing.public_id])
        )

        self.assertEqual(response.status_code, 405)

    def test_buyer_creates_one_conversation_and_reuses_it(self):
        self.client.force_login(self.buyer)
        url = reverse("chat_start", args=[self.listing.public_id])

        response = self.client.post(url)
        conversation = Conversation.objects.get()
        self.assertRedirects(
            response,
            reverse("chat_thread", args=[conversation.public_id]),
        )

        self.client.post(url)
        self.assertEqual(Conversation.objects.count(), 1)

    def test_listing_owner_cannot_start_a_conversation(self):
        self.client.force_login(self.farmer)

        response = self.client.post(
            reverse("chat_start", args=[self.listing.public_id])
        )

        self.assertEqual(response.status_code, 403)

    def test_other_farmer_cannot_start_a_conversation(self):
        other_farmer = create_farmer("other-farmer")
        self.client.force_login(other_farmer)

        response = self.client.post(
            reverse("chat_start", args=[self.listing.public_id])
        )

        self.assertEqual(response.status_code, 403)

    def test_draft_and_archived_listings_cannot_start_a_conversation(self):
        self.client.force_login(self.buyer)
        for status in (Listing.Status.DRAFT, Listing.Status.ARCHIVED):
            listing = create_listing(self.farmer, title=f"{status}", status=status)
            response = self.client.post(
                reverse("chat_start", args=[listing.public_id])
            )
            self.assertEqual(response.status_code, 404)

    def test_thread_is_visible_to_both_participants(self):
        conversation = create_conversation(self.listing, self.buyer)
        url = reverse("chat_thread", args=[conversation.public_id])

        for user in (self.buyer, self.farmer):
            self.client.force_login(user)
            response = self.client.get(url)
            self.assertEqual(response.status_code, 200)

    def test_thread_is_hidden_from_a_third_user_and_unknown_ids(self):
        conversation = create_conversation(self.listing, self.buyer)
        self.client.force_login(self.stranger)

        response = self.client.get(
            reverse("chat_thread", args=[conversation.public_id])
        )
        self.assertEqual(response.status_code, 404)

        response = self.client.get(reverse("chat_thread", args=[uuid.uuid4()]))
        self.assertEqual(response.status_code, 404)

    def test_opening_the_thread_marks_only_the_viewer_as_read(self):
        conversation = create_conversation(self.listing, self.buyer)
        Message.objects.create(
            conversation=conversation, sender=self.buyer, body="hello"
        )
        self.client.force_login(self.farmer)

        self.client.get(reverse("chat_thread", args=[conversation.public_id]))

        conversation.refresh_from_db()
        self.assertIsNotNone(conversation.farmer_last_read_at)
        self.assertIsNone(conversation.buyer_last_read_at)

    def test_inbox_counts_unread_messages_with_a_null_read_timestamp(self):
        conversation = create_conversation(self.listing, self.buyer)
        self.assertIsNone(conversation.farmer_last_read_at)
        for _ in range(3):
            Message.objects.create(
                conversation=conversation, sender=self.buyer, body="hello"
            )
        self.client.force_login(self.farmer)

        response = self.client.get(reverse("chat"))

        self.assertContains(response, "3 new")

        self.client.get(reverse("chat_thread", args=[conversation.public_id]))
        response = self.client.get(reverse("chat"))
        self.assertNotContains(response, "3 new")

    def test_history_before_returns_older_messages_ascending(self):
        conversation = create_conversation(self.listing, self.buyer)
        messages = [
            Message.objects.create(
                conversation=conversation, sender=self.buyer, body=f"m{index}"
            )
            for index in range(3)
        ]
        self.client.force_login(self.buyer)

        response = self.client.get(
            reverse("chat_history", args=[conversation.public_id]),
            {"before": messages[2].pk},
        )

        payload = response.json()
        self.assertEqual(
            [item["body"] for item in payload["messages"]],
            ["m0", "m1"],
        )
        self.assertFalse(payload["has_more"])

    def test_history_before_reports_more_pages(self):
        conversation = create_conversation(self.listing, self.buyer)
        for index in range(52):
            Message.objects.create(
                conversation=conversation, sender=self.buyer, body=f"m{index}"
            )
        self.client.force_login(self.buyer)

        response = self.client.get(
            reverse("chat_history", args=[conversation.public_id]),
            {"before": Message.objects.order_by("-id").first().pk},
        )

        payload = response.json()
        self.assertEqual(len(payload["messages"]), 50)
        self.assertTrue(payload["has_more"])

    def test_history_after_returns_only_newer_messages(self):
        conversation = create_conversation(self.listing, self.buyer)
        messages = [
            Message.objects.create(
                conversation=conversation, sender=self.buyer, body=f"m{index}"
            )
            for index in range(3)
        ]
        self.client.force_login(self.farmer)

        response = self.client.get(
            reverse("chat_history", args=[conversation.public_id]),
            {"after": messages[0].pk},
        )

        payload = response.json()
        self.assertEqual(
            [item["body"] for item in payload["messages"]],
            ["m1", "m2"],
        )

    def test_history_rejects_a_bad_cursor(self):
        conversation = create_conversation(self.listing, self.buyer)
        self.client.force_login(self.buyer)
        url = reverse("chat_history", args=[conversation.public_id])

        for params in ({"before": "abc"}, {}, {"before": 1, "after": 2}):
            response = self.client.get(url, params)
            self.assertEqual(response.status_code, 400)

    def test_history_hides_the_thread_from_non_participants(self):
        conversation = create_conversation(self.listing, self.buyer)
        self.client.force_login(self.stranger)

        response = self.client.get(
            reverse("chat_history", args=[conversation.public_id]),
            {"before": 1},
        )

        self.assertEqual(response.status_code, 404)

    def test_detail_page_offers_chat_only_to_buyers(self):
        response = self.client.get(self.detail_url)
        self.assertContains(response, "Log in to message the seller")

        self.client.force_login(self.buyer)
        response = self.client.get(self.detail_url)
        self.assertContains(response, "Message seller")

        self.client.force_login(self.farmer)
        response = self.client.get(self.detail_url)
        self.assertNotContains(response, "Message seller")

    def test_navigation_links_to_messages_for_signed_in_users(self):
        chat_url = reverse("chat")

        response = self.client.get(reverse("listings"))
        self.assertNotContains(response, f'href="{chat_url}"')

        self.client.force_login(self.buyer)
        response = self.client.get(reverse("listings"))
        self.assertContains(response, f'href="{chat_url}"')
        self.assertContains(response, ">Messages<")

    def test_browse_page_renders_no_template_comment_markers(self):
        # A multi-line {# #} is not a Django comment; it leaks as page text.
        response = self.client.get(reverse("listings"))
        self.assertNotContains(response, "{#")

    def test_listing_cards_carry_no_inquire_action(self):
        """Inquiry starts from the detail page, not from a browse or saved card."""

        browse = reverse("listings")
        for user in (None, self.buyer, self.farmer, self.stranger):
            if user is not None:
                self.client.force_login(user)
            response = self.client.get(browse)
            self.assertNotContains(response, "Inquire")

        self.client.force_login(self.buyer)
        response = self.client.get(self.detail_url)
        self.assertContains(response, "Message seller")


class OfferTests(TestCase):
    def setUp(self):
        self.farmer = create_farmer("farmer")
        self.buyer = create_buyer("buyer")
        self.stranger = create_buyer("stranger")
        self.listing = create_listing(self.farmer)
        self.conversation = create_conversation(self.listing, self.buyer)
        self.detail_url = reverse(
            "listing_detail", args=[self.listing.public_id]
        )
        self.thread_url = reverse(
            "chat_thread", args=[self.conversation.public_id]
        )
        self.create_url = reverse(
            "chat_offer_create", args=[self.conversation.public_id]
        )

    def respond_url(self, offer):
        return reverse(
            "chat_offer_respond",
            args=[self.conversation.public_id, offer.public_id],
        )

    def make_offer(self, price="8.00", quantity="5"):
        self.client.force_login(self.buyer)
        # TestCase defers on_commit callbacks; capture them so the farmer's
        # notification is created just as it is after a real request.
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(
                self.create_url,
                {"unit_price": price, "quantity": quantity},
            )
        return Offer.objects.order_by("-id").first()

    def decline(self, offer):
        self.client.force_login(self.farmer)
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(self.respond_url(offer), {"action": "decline"})

    def set_asking_price(self, price):
        self.listing.price = Decimal(price)
        self.listing.save(update_fields=["price"])

    def test_detail_shows_message_and_offer_buttons_to_a_buyer(self):
        self.client.force_login(self.buyer)

        response = self.client.get(self.detail_url)

        self.assertContains(response, "Message seller")
        self.assertContains(response, "Make an offer")

    def test_offer_button_is_hidden_from_the_farmer(self):
        self.client.force_login(self.farmer)

        response = self.client.get(self.detail_url)

        self.assertNotContains(response, "Make an offer")

    def test_guests_get_login_links_for_both_actions(self):
        response = self.client.get(self.detail_url)

        self.assertContains(response, "Log in to message the seller")
        self.assertContains(response, "Log in to make an offer")

    def test_offer_start_opens_the_thread_on_the_composer(self):
        self.client.force_login(self.buyer)

        response = self.client.post(
            reverse("chat_start", args=[self.listing.public_id]),
            {"intent": "offer"},
        )

        self.assertEqual(response.url, f"{self.thread_url}?offer=1")

    def test_buyer_offer_notifies_the_farmer_and_queues_email(self):
        offer = self.make_offer("8.00")

        self.assertEqual(offer.status, Offer.Status.PENDING)
        self.assertEqual(offer.listing_price, Decimal("10.00"))
        notification = Notification.objects.get(recipient=self.farmer)
        self.assertEqual(notification.kind, Notification.Kind.OFFER)
        self.assertEqual(notification.actor, self.buyer)
        self.assertIn("₱8.00 / kg", notification.body)
        self.assertNotIn("Offered price extremely low", notification.body)
        self.assertEqual(
            NotificationDelivery.objects.get().dedupe_key,
            f"offer:{self.conversation.pk}",
        )

    def test_an_offer_needs_a_quantity(self):
        self.client.force_login(self.buyer)

        response = self.client.post(
            self.create_url, {"unit_price": "8.00"}, follow=True
        )

        self.assertFalse(Offer.objects.exists())
        self.assertContains(
            response,
            "Enter how much you want and the price per unit, at least ₱0.01.",
        )

    def test_total_is_the_price_times_the_quantity(self):
        offer = self.make_offer("8.00", "5")

        self.assertEqual(offer.quantity, Decimal("5.00"))
        self.assertEqual(offer.total, Decimal("40.00"))
        self.assertEqual(offer.quantity_text, "5")

    def test_offer_without_a_quantity_has_no_total(self):
        offer = Offer.objects.create(
            conversation=self.conversation,
            buyer=self.buyer,
            unit_price=Decimal("8.00"),
            unit="kg",
        )

        self.assertIsNone(offer.total)
        self.assertEqual(offer.quantity_text, "")

    def test_accepted_offer_shows_the_amount_and_total(self):
        offer = self.make_offer("8.00", "5")
        self.client.force_login(self.farmer)

        self.client.post(self.respond_url(offer), {"action": "accept"})

        response = self.client.get(self.thread_url)
        self.assertContains(response, "Agreed price: ₱8.00 / kg for 5 kg")
        self.assertContains(response, "Total ₱40.00")

    def test_offer_within_stock_is_not_flagged(self):
        offer = self.make_offer("8.00", "5")

        self.assertFalse(offer.exceeds_stock)

    def test_offer_above_stock_is_flagged(self):
        offer = self.make_offer("8.00", "12")

        self.assertTrue(offer.exceeds_stock)

    def test_legacy_offer_without_quantity_is_not_flagged(self):
        offer = Offer.objects.create(
            conversation=self.conversation,
            buyer=self.buyer,
            unit_price=Decimal("8.00"),
            unit="kg",
        )

        self.assertFalse(offer.exceeds_stock)

    def test_buyer_sees_the_stock_caution_under_the_quantity(self):
        self.client.force_login(self.buyer)

        response = self.client.get(self.thread_url)

        self.assertContains(response, "data-offer-stock-warning")
        self.assertContains(response, "proceed with caution")
        self.assertContains(response, 'data-listing-stock="5"')

    def test_farmer_sees_the_over_stock_warning_and_dialog(self):
        self.make_offer("8.00", "12")
        self.client.force_login(self.farmer)

        response = self.client.get(self.thread_url)

        self.assertContains(response, "but only 5 kg is published")
        self.assertContains(response, "offer-stock-dialog")
        self.assertContains(response, "Accept anyway")
        self.assertContains(response, "Update stock")

    def test_within_stock_offer_opens_no_dialog(self):
        self.make_offer("8.00", "2")
        self.client.force_login(self.farmer)

        response = self.client.get(self.thread_url)

        self.assertNotContains(response, "offer-stock-dialog")

    def test_low_offer_carries_a_fraud_caution(self):
        self.set_asking_price("100.00")

        offer = self.make_offer("20.00")

        self.assertTrue(offer.is_low_offer)
        notification = Notification.objects.get(recipient=self.farmer)
        self.assertIn("20% of your ₱100.00 asking price", notification.body)
        self.assertIn(
            "Offered price extremely low, kindly consider your next action.",
            notification.body,
        )

    def test_farmer_sees_the_caution_on_the_pinned_panel(self):
        self.set_asking_price("100.00")
        self.make_offer("20.00")
        self.client.force_login(self.farmer)

        response = self.client.get(self.thread_url)

        self.assertContains(response, "Caution:")
        self.assertContains(response, "20% of your ₱100.00 asking price")

    def test_only_one_offer_waits_for_an_answer(self):
        self.make_offer("8.00")
        self.client.force_login(self.buyer)

        response = self.client.post(
            self.create_url, {"unit_price": "9.00", "quantity": "2"}
        )

        self.assertEqual(response.status_code, 302)
        self.assertEqual(Offer.objects.count(), 1)
        self.assertEqual(Offer.objects.filter(status=Offer.Status.PENDING).count(), 1)

    def test_decline_keeps_the_thread_open_and_allows_another_offer(self):
        first = self.make_offer("8.00")

        self.decline(first)

        first.refresh_from_db()
        self.assertEqual(first.status, Offer.Status.DECLINED)
        self.client.force_login(self.buyer)
        response = self.client.post(
            self.create_url, {"unit_price": "9.00", "quantity": "2"}
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(
            Offer.objects.filter(status=Offer.Status.PENDING).count(), 1
        )
        self.assertEqual(
            Conversation.objects.get(pk=self.conversation.pk).listing_title,
            "Tomatoes",
        )

    def test_two_declines_use_up_the_offer_limit(self):
        for price in ("8.00", "9.00"):
            self.decline(self.make_offer(price))

        self.client.force_login(self.buyer)
        self.client.post(
            self.create_url, {"unit_price": "9.50", "quantity": "2"}
        )

        self.assertEqual(Offer.objects.count(), 2)
        self.assertFalse(
            Offer.objects.filter(status=Offer.Status.PENDING).exists()
        )
        self.assertFalse(self.conversation.can_offer(self.buyer))

    def test_last_decline_does_not_promise_another_offer(self):
        self.decline(self.make_offer("8.00"))
        second = self.make_offer("9.00")

        self.client.force_login(self.farmer)
        # Render the thread once so the messages queued by the setup requests
        # are consumed; otherwise the followed page replays them and the
        # assertion below could not tell this decline's message apart.
        self.client.get(self.thread_url)
        with self.captureOnCommitCallbacks(execute=True):
            response = self.client.post(
                self.respond_url(second),
                {"action": "decline"},
                follow=True,
            )

        shown = [str(message) for message in response.context["messages"]]
        self.assertIn(
            "Offer declined. That was the buyer's last offer in this "
            "conversation.",
            shown,
        )
        self.assertNotIn(
            "Offer declined. The buyer can send another one.", shown
        )

    def test_first_decline_still_offers_another_try(self):
        first = self.make_offer("8.00")

        self.client.force_login(self.farmer)
        with self.captureOnCommitCallbacks(execute=True):
            response = self.client.post(
                self.respond_url(first),
                {"action": "decline"},
                follow=True,
            )

        shown = [str(message) for message in response.context["messages"]]
        self.assertIn("Offer declined. The buyer can send another one.", shown)

    def test_accept_finalizes_the_price_and_blocks_further_offers(self):
        offer = self.make_offer("8.00")
        self.client.force_login(self.farmer)

        self.client.post(self.respond_url(offer), {"action": "accept"})

        offer.refresh_from_db()
        self.assertEqual(offer.status, Offer.Status.ACCEPTED)
        self.assertEqual(offer.decided_by, self.farmer)
        response = self.client.get(self.thread_url)
        self.assertContains(response, "Agreed price: ₱8.00 / kg")
        self.assertEqual(response.context["accepted_offer"].pk, offer.pk)
        self.assertFalse(response.context["can_offer"])
        self.assertFalse(response.context["can_respond"])

        self.client.force_login(self.buyer)
        self.client.post(
            self.create_url, {"unit_price": "6.00", "quantity": "2"}
        )
        self.assertEqual(Offer.objects.count(), 1)

    def test_accepting_deducts_the_offered_quantity(self):
        offer = self.make_offer("8.00", "2")

        self.client.force_login(self.farmer)
        self.client.post(self.respond_url(offer), {"action": "accept"})

        self.listing.refresh_from_db()
        self.assertEqual(self.listing.stock_quantity, Decimal("3.00"))
        self.assertEqual(self.listing.status, Listing.Status.ACTIVE)

    def test_accepting_the_last_unit_marks_the_listing_sold_out(self):
        offer = self.make_offer("8.00", "5")

        self.client.force_login(self.farmer)
        self.client.post(self.respond_url(offer), {"action": "accept"})

        self.listing.refresh_from_db()
        self.assertEqual(self.listing.stock_quantity, Decimal("0.00"))
        self.assertEqual(self.listing.status, Listing.Status.SOLD_OUT)
        self.assertIsNotNone(self.listing.sold_out_at)

        # A sold-out listing stays in browse with its banner; the detail page
        # says so too, and further offers are closed.
        response = self.client.get(
            reverse("listing_detail", args=[self.listing.public_id])
        )
        self.assertContains(response, "Sold out")
        self.client.force_login(self.buyer)
        self.assertFalse(self.client.get(self.thread_url).context["can_offer"])

    def test_accepting_above_stock_clamps_at_zero(self):
        offer = self.make_offer("8.00", "9")

        self.client.force_login(self.farmer)
        self.client.post(self.respond_url(offer), {"action": "accept"})

        self.listing.refresh_from_db()
        self.assertEqual(self.listing.stock_quantity, Decimal("0.00"))
        self.assertEqual(self.listing.status, Listing.Status.SOLD_OUT)

    def test_declining_leaves_the_stock_alone(self):
        offer = self.make_offer("8.00", "2")

        self.decline(offer)

        self.listing.refresh_from_db()
        self.assertEqual(self.listing.stock_quantity, Decimal("5.00"))
        self.assertEqual(self.listing.status, Listing.Status.ACTIVE)

    def test_accept_message_reports_the_stock_left(self):
        offer = self.make_offer("8.00", "2")

        self.client.force_login(self.farmer)
        self.client.post(self.respond_url(offer), {"action": "accept"})

        message = Message.objects.get(conversation=self.conversation)
        self.assertIn("3 kg left in stock.", message.body)

    def test_decision_is_posted_into_the_conversation(self):
        offer = self.make_offer("8.00")
        self.decline(offer)

        message = Message.objects.get(conversation=self.conversation)
        self.assertEqual(message.sender, self.farmer)
        self.assertIn("Offer declined", message.body)

    def test_offer_endpoints_reject_get(self):
        offer = self.make_offer("8.00")
        self.client.force_login(self.farmer)

        self.assertEqual(self.client.get(self.create_url).status_code, 405)
        self.assertEqual(
            self.client.get(self.respond_url(offer)).status_code, 405
        )

    def test_offer_endpoints_hide_the_thread_from_outsiders(self):
        offer = self.make_offer("8.00")
        other_farmer = create_farmer("other-farmer")

        for user in (self.stranger, other_farmer):
            self.client.force_login(user)
            self.assertEqual(
                self.client.post(
                    self.create_url,
                    {"unit_price": "5.00", "quantity": "2"},
                ).status_code,
                404,
            )
            self.assertEqual(
                self.client.post(
                    self.respond_url(offer), {"action": "accept"}
                ).status_code,
                404,
            )

    def test_farmer_sees_accept_and_decline_for_a_pending_offer(self):
        self.make_offer("8.00")
        self.client.force_login(self.farmer)

        response = self.client.get(self.thread_url)

        self.assertContains(response, "Accept offer")
        self.assertContains(response, "Decline")
        self.assertContains(response, "0 of 2 declines used")

    def test_buyer_cannot_offer_below_a_cent(self):
        self.client.force_login(self.buyer)

        for price in ("0", "-1", ""):
            with self.subTest(price=price):
                self.client.post(
                    self.create_url,
                    {"unit_price": price, "quantity": "2"},
                )

        self.assertEqual(Offer.objects.count(), 0)


    def test_farmer_cannot_create_an_offer(self):
        self.client.force_login(self.farmer)

        response = self.client.post(
            self.create_url, {"unit_price": "5.00", "quantity": "2"}
        )

        self.assertEqual(response.status_code, 404)
        self.assertEqual(Offer.objects.count(), 0)

    def test_other_farmer_sees_no_listing_cta(self):
        other_farmer = create_farmer("other-farmer")
        self.client.force_login(other_farmer)

        response = self.client.get(self.detail_url)

        self.assertNotContains(response, "Message seller")
        self.assertNotContains(response, "Make an offer")

    def test_invalid_prices_redirect_with_a_message(self):
        self.client.force_login(self.buyer)

        for price in ("0.00", "-1.00", "abc", ""):
            with self.subTest(price=price):
                response = self.client.post(
                    self.create_url,
                    {"unit_price": price, "quantity": "2"},
                    follow=True,
                )
                self.assertEqual(response.status_code, 200)
                self.assertContains(
                    response,
                    "Enter how much you want and the price per unit, at least ₱0.01.",
                )

        self.assertEqual(Offer.objects.count(), 0)

    def test_offer_snapshots_the_unit_and_listing_price(self):
        offer = self.make_offer("8.00")

        self.assertEqual(offer.unit, "kg")
        self.assertEqual(offer.listing_price, Decimal("10.00"))
        self.assertEqual(offer.buyer, self.buyer)

    def test_free_listing_offers_never_flag(self):
        free_listing = Listing.objects.create(
            available_on="2026-12-01",
            farmer=self.farmer,
            category=self.listing.category,
            title="Free chayote",
            description="Help yourself.",
            is_free=True,
            price=None,
            unit=Listing.Unit.KILOGRAM,
            stock_quantity=5,
            status=Listing.Status.ACTIVE,
        )
        conversation = create_conversation(free_listing, self.buyer)
        self.client.force_login(self.buyer)
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(
                reverse("chat_offer_create", args=[conversation.public_id]),
                {"unit_price": "0.50", "quantity": "3"},
            )

        offer = Offer.objects.get(conversation=conversation)
        self.assertIsNone(offer.listing_price)
        self.assertFalse(offer.is_low_offer)
        notification = Notification.objects.get(recipient=self.farmer)
        self.assertNotIn("Offered price extremely low", notification.body)

    def test_offer_at_the_thirty_percent_mark_is_not_flagged(self):
        self.set_asking_price("100.00")

        offer = self.make_offer("70.00")

        self.assertFalse(offer.is_low_offer)
        self.assertEqual(offer.price_percent, 70)
        notification = Notification.objects.get(recipient=self.farmer)
        self.assertNotIn("Offered price extremely low", notification.body)

    def test_offer_just_below_the_thirty_percent_mark_is_flagged(self):
        self.set_asking_price("100.00")

        offer = self.make_offer("69.99")

        self.assertTrue(offer.is_low_offer)
        notification = Notification.objects.get(recipient=self.farmer)
        self.assertIn("Offered price extremely low", notification.body)

    def test_buyer_cannot_respond_to_an_offer(self):
        offer = self.make_offer("8.00")
        self.client.force_login(self.buyer)

        response = self.client.post(
            self.respond_url(offer), {"action": "accept"}
        )

        self.assertEqual(response.status_code, 404)
        offer.refresh_from_db()
        self.assertEqual(offer.status, Offer.Status.PENDING)

    def test_only_the_conversations_own_offer_can_be_decided(self):
        self.make_offer("8.00")
        other_listing = create_listing(self.farmer, title="Okra")
        other_conversation = create_conversation(other_listing, self.buyer)
        other_offer = Offer.objects.create(
            conversation=other_conversation,
            buyer=self.buyer,
            unit_price=Decimal("5.00"),
            unit="kg",
            listing_price=Decimal("10.00"),
        )
        self.client.force_login(self.farmer)

        response = self.client.post(
            reverse(
                "chat_offer_respond",
                args=[self.conversation.public_id, other_offer.public_id],
            ),
            {"action": "accept"},
        )

        self.assertEqual(response.status_code, 302)
        other_offer.refresh_from_db()
        self.assertEqual(other_offer.status, Offer.Status.PENDING)
        self.assertFalse(
            Message.objects.filter(conversation=self.conversation).exists()
        )

    def test_a_decided_offer_cannot_be_decided_again(self):
        offer = self.make_offer("8.00")
        self.client.force_login(self.farmer)
        self.client.post(self.respond_url(offer), {"action": "accept"})

        response = self.client.post(
            self.respond_url(offer), {"action": "decline"}
        )

        self.assertEqual(response.status_code, 302)
        offer.refresh_from_db()
        self.assertEqual(offer.status, Offer.Status.ACCEPTED)
        self.assertEqual(
            Message.objects.filter(conversation=self.conversation).count(), 1
        )

    def test_accept_records_the_decision_time(self):
        offer = self.make_offer("8.00")
        self.client.force_login(self.farmer)

        self.client.post(self.respond_url(offer), {"action": "accept"})

        offer.refresh_from_db()
        self.assertIsNotNone(offer.decided_at)
        self.assertEqual(offer.decided_by, self.farmer)

    def test_thread_shows_the_declined_count_and_stays_usable(self):
        offer = self.make_offer("8.00")
        self.decline(offer)
        self.client.force_login(self.buyer)

        response = self.client.get(self.thread_url)

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "1 of 2 declines used")
        self.assertContains(response, "The conversation stays open.")

    def test_second_decline_shows_the_exhausted_limit(self):
        for price in ("8.00", "9.00"):
            self.decline(self.make_offer(price))
        self.client.force_login(self.buyer)

        response = self.client.get(self.thread_url)

        self.assertContains(response, "2 of 2 declines used")
        self.assertContains(response, "no more offers")
        self.assertEqual(response.context["declined_count"], 2)
        self.assertIsNone(response.context["accepted_offer"])
        self.assertFalse(response.context["can_offer"])

    def test_decline_message_records_the_asking_price_percentage(self):
        self.set_asking_price("100.00")
        offer = self.make_offer("20.00")

        self.decline(offer)

        message = Message.objects.get(conversation=self.conversation)
        self.assertIn("Offer declined", message.body)
        self.assertIn("20% of the asking price", message.body)

    def test_accept_message_records_the_asking_price_percentage(self):
        self.set_asking_price("100.00")
        offer = self.make_offer("40.00")
        self.client.force_login(self.farmer)

        self.client.post(self.respond_url(offer), {"action": "accept"})

        message = Message.objects.get(conversation=self.conversation)
        self.assertIn("Offer accepted", message.body)
        self.assertIn("40% of the asking price", message.body)

    def test_a_decision_notifies_the_buyer_through_the_chat_path(self):
        offer = self.make_offer("8.00")
        self.client.force_login(self.farmer)
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(self.respond_url(offer), {"action": "decline"})

        # The decision reaches the buyer twice on purpose: as the thread
        # message it is written into, and as its own log row with the amount.
        rows = Notification.objects.filter(recipient=self.buyer)
        self.assertEqual(rows.count(), 2)
        message_row = rows.get(kind=Notification.Kind.MESSAGE)
        self.assertEqual(message_row.conversation, self.conversation)
        decision_row = rows.get(kind=Notification.Kind.OFFER_DECLINED)
        self.assertEqual(decision_row.conversation, self.conversation)
        self.assertEqual(
            NotificationDelivery.objects.filter(
                dedupe_key=f"chat:{self.conversation.pk}"
            ).count(),
            1,
        )

    @override_settings(MARKETPLACE_RATE_LIMITS_ENABLED=True, OFFER_RATE=(1, 60))
    def test_offer_rate_limit_returns_429_with_retry_after(self):
        self.client.force_login(self.buyer)
        self.client.post(
            self.create_url, {"unit_price": "8.00", "quantity": "2"}
        )

        response = self.client.post(
            self.create_url, {"unit_price": "9.00", "quantity": "2"}
        )

        self.assertEqual(response.status_code, 429)
        self.assertEqual(response["Retry-After"], "60")
        self.assertEqual(Offer.objects.count(), 1)

    def test_thread_context_flags_follow_the_negotiation(self):
        self.client.force_login(self.buyer)
        response = self.client.get(self.thread_url)
        self.assertIsNone(response.context["latest_offer"])
        self.assertIsNone(response.context["accepted_offer"])
        self.assertEqual(response.context["declined_count"], 0)
        self.assertEqual(response.context["max_declines"], 2)
        self.assertTrue(response.context["can_offer"])
        self.assertFalse(response.context["can_respond"])

        offer = self.make_offer("8.00")
        response = self.client.get(self.thread_url)
        self.assertEqual(response.context["latest_offer"].pk, offer.pk)
        self.assertFalse(response.context["can_offer"])
        self.assertFalse(response.context["can_respond"])

        self.client.force_login(self.farmer)
        response = self.client.get(self.thread_url)
        self.assertTrue(response.context["can_respond"])
        self.assertFalse(response.context["can_offer"])


class OfferStockUpdateTests(TestCase):
    """The farmer's other answer to an over-stock offer: raise the stock."""

    def setUp(self):
        self.farmer = create_farmer("farmer")
        self.buyer = create_buyer("buyer")
        self.listing = create_listing(self.farmer)
        self.conversation = create_conversation(self.listing, self.buyer)
        self.offer = Offer.objects.create(
            conversation=self.conversation,
            buyer=self.buyer,
            unit_price=Decimal("8.00"),
            unit="kg",
            quantity=Decimal("12.00"),
        )
        self.stock_url = reverse(
            "chat_offer_stock",
            args=[self.conversation.public_id, self.offer.public_id],
        )

    def test_the_farmer_raises_the_stock(self):
        self.client.force_login(self.farmer)

        response = self.client.post(
            self.stock_url, {"stock_quantity": "20"}, follow=True
        )

        self.listing.refresh_from_db()
        self.assertEqual(self.listing.stock_quantity, Decimal("20.00"))
        self.assertContains(response, "Stock updated to 20 kg.")

    def test_restocking_a_sold_out_listing_reopens_it(self):
        self.listing.status = Listing.Status.SOLD_OUT
        self.listing.stock_quantity = Decimal("0")
        self.listing.sold_out_at = timezone.now()
        self.listing.status_note = "Back in January."
        self.listing.save()

        self.client.force_login(self.farmer)
        self.client.post(self.stock_url, {"stock_quantity": "15"})

        self.listing.refresh_from_db()
        self.assertEqual(self.listing.status, Listing.Status.ACTIVE)
        self.assertEqual(self.listing.stock_quantity, Decimal("15.00"))
        self.assertIsNone(self.listing.sold_out_at)
        self.assertEqual(self.listing.status_note, "")

    def test_the_buyer_cannot_change_the_stock(self):
        self.client.force_login(self.buyer)

        response = self.client.post(self.stock_url, {"stock_quantity": "50"})

        self.assertEqual(response.status_code, 404)
        self.listing.refresh_from_db()
        self.assertEqual(self.listing.stock_quantity, Decimal("5.00"))

    def test_a_non_number_is_refused(self):
        self.client.force_login(self.farmer)

        response = self.client.post(
            self.stock_url, {"stock_quantity": "a lot"}, follow=True
        )

        self.listing.refresh_from_db()
        self.assertEqual(self.listing.stock_quantity, Decimal("5.00"))
        self.assertContains(response, "Enter the available stock above zero.")

    def test_zero_is_refused_because_an_active_listing_needs_stock(self):
        self.client.force_login(self.farmer)

        self.client.post(self.stock_url, {"stock_quantity": "0"})

        self.listing.refresh_from_db()
        self.assertEqual(self.listing.stock_quantity, Decimal("5.00"))
        self.assertEqual(self.listing.status, Listing.Status.ACTIVE)

    def test_a_deleted_listing_cannot_be_restocked(self):
        self.conversation.listing = None
        self.conversation.save(update_fields=["listing"])
        self.client.force_login(self.farmer)

        response = self.client.post(
            self.stock_url, {"stock_quantity": "9"}, follow=True
        )

        self.assertContains(response, "This listing was deleted")


class RecordingLayer:
    """Async channel-layer stand-in that records group_send calls."""

    def __init__(self):
        self.calls = []

    async def group_send(self, group, event):
        self.calls.append((group, event))


class OfferBroadcastTests(TestCase):
    def test_decision_broadcasts_a_message_frame(self):
        farmer = create_farmer("farmer")
        buyer = create_buyer("buyer")
        listing = create_listing(farmer)
        conversation = create_conversation(listing, buyer)
        offer = Offer.objects.create(
            conversation=conversation,
            buyer=buyer,
            unit_price=Decimal("8.00"),
            unit="kg",
            listing_price=listing.price,
        )
        layer = RecordingLayer()
        self.client.force_login(farmer)

        with mock.patch("chat.views.get_channel_layer", return_value=layer):
            self.client.post(
                reverse(
                    "chat_offer_respond",
                    args=[conversation.public_id, offer.public_id],
                ),
                {"action": "accept"},
            )

        self.assertEqual(len(layer.calls), 1)
        group, event = layer.calls[0]
        self.assertEqual(group, f"chat_{conversation.pk}")
        self.assertEqual(event["type"], "chat.message")
        self.assertEqual(event["payload"]["type"], "message")
        self.assertIn("Offer accepted", event["payload"]["body"])


@override_settings(
    CHANNEL_LAYERS={"default": {"BACKEND": "channels.layers.InMemoryChannelLayer"}}
)
class ChatConsumerTests(TransactionTestCase):
    def setUp(self):
        self.farmer = create_farmer("farmer")
        self.buyer = create_buyer("buyer")
        self.stranger = create_buyer("stranger")
        self.listing = create_listing(self.farmer)
        self.conversation = create_conversation(self.listing, self.buyer)

    def socket_path(self):
        return f"/ws/chat/{self.conversation.public_id}/"

    async def connect_as(self, user):
        communicator = WebsocketCommunicator(
            URLRouter(websocket_urlpatterns), self.socket_path()
        )
        communicator.scope["user"] = user
        connected, _ = await communicator.connect()
        return communicator, connected

    async def stop(self, communicator, connected):
        if connected:
            await communicator.disconnect()

    async def test_anonymous_connection_is_rejected(self):
        communicator, connected = await self.connect_as(AnonymousUser())

        self.assertFalse(connected)
        await self.stop(communicator, connected)

    async def test_non_participant_connection_is_rejected(self):
        communicator, connected = await self.connect_as(self.stranger)

        self.assertFalse(connected)
        await self.stop(communicator, connected)

    async def test_message_reaches_both_participants_and_is_persisted(self):
        buyer_ws, buyer_connected = await self.connect_as(self.buyer)
        farmer_ws, farmer_connected = await self.connect_as(self.farmer)
        self.assertTrue(buyer_connected)
        self.assertTrue(farmer_connected)

        await buyer_ws.send_json_to({"body": "hello"})

        for communicator in (buyer_ws, farmer_ws):
            payload = await communicator.receive_json_from()
            self.assertEqual(payload["type"], "message")
            self.assertEqual(payload["body"], "hello")

        messages = await database_sync_to_async(list)(Message.objects.all())
        self.assertEqual(len(messages), 1)

        conversation = await database_sync_to_async(Conversation.objects.get)(
            pk=self.conversation.pk
        )
        self.assertIsNotNone(conversation.last_message_at)
        self.assertIsNotNone(conversation.buyer_last_read_at)

        await buyer_ws.disconnect()
        await farmer_ws.disconnect()

    async def test_message_creates_the_recipients_notification(self):
        buyer_ws, connected = await self.connect_as(self.buyer)
        self.assertTrue(connected)

        await buyer_ws.send_json_to({"body": "hello"})
        payload = await buyer_ws.receive_json_from()
        self.assertEqual(payload["type"], "message")

        count = await database_sync_to_async(
            Notification.objects.filter(recipient=self.farmer).count
        )()
        self.assertEqual(count, 1)

        await buyer_ws.disconnect()

    async def test_invalid_bodies_create_no_messages(self):
        buyer_ws, connected = await self.connect_as(self.buyer)
        self.assertTrue(connected)

        for body in ("", "   ", "x" * 2001, 123):
            await buyer_ws.send_json_to({"body": body})
            payload = await buyer_ws.receive_json_from()
            self.assertEqual(payload["type"], "error")
            self.assertEqual(payload["code"], "invalid")

        count = await database_sync_to_async(Message.objects.count)()
        self.assertEqual(count, 0)

        await buyer_ws.disconnect()

    async def test_malformed_json_frame_does_not_close_the_socket(self):
        buyer_ws, connected = await self.connect_as(self.buyer)
        self.assertTrue(connected)

        await buyer_ws.send_to(text_data="{not json")
        payload = await buyer_ws.receive_json_from()
        self.assertEqual(payload["type"], "error")

        await buyer_ws.send_json_to({"body": "still here"})
        payload = await buyer_ws.receive_json_from()
        self.assertEqual(payload["body"], "still here")

        await buyer_ws.disconnect()

    async def test_sixth_message_within_the_window_is_rate_limited(self):
        buyer_ws, connected = await self.connect_as(self.buyer)
        self.assertTrue(connected)

        # Five saves and their notifications can take longer than the real
        # five-second window on a slow database, which would turn this into a
        # test of machine speed instead of the limiter's rule. A one-hour
        # window keeps all six messages inside the window under test.
        with mock.patch("chat.consumers.RATE_LIMIT_WINDOW", 3600.0):
            for index in range(5):
                await buyer_ws.send_json_to({"body": f"m{index}"})
                payload = await buyer_ws.receive_json_from()
                self.assertEqual(payload["type"], "message")

            await buyer_ws.send_json_to({"body": "one too many"})
            payload = await buyer_ws.receive_json_from()
            self.assertEqual(payload["type"], "error")
            self.assertEqual(payload["code"], "rate_limited")

        count = await database_sync_to_async(Message.objects.count)()
        self.assertEqual(count, 5)

        await buyer_ws.disconnect()

    async def test_client_supplied_sender_is_ignored(self):
        buyer_ws, connected = await self.connect_as(self.buyer)
        self.assertTrue(connected)

        await buyer_ws.send_json_to(
            {"body": "spoofed", "sender_id": self.farmer.pk}
        )
        await buyer_ws.receive_json_from()

        message = await database_sync_to_async(Message.objects.get)()
        self.assertEqual(message.sender_id, self.buyer.pk)

        await buyer_ws.disconnect()


from reviews.models import Review as ReviewModel


class ReviewButtonTests(TestCase):
    """The accepted offer is what turns the offer panel into a review prompt."""

    def setUp(self):
        self.farmer = create_farmer("farmer")
        self.buyer = create_buyer("buyer")
        self.listing = create_listing(self.farmer)
        self.conversation = create_conversation(self.listing, self.buyer)
        self.offer = Offer.objects.create(
            conversation=self.conversation,
            buyer=self.buyer,
            unit_price=Decimal("8.00"),
            unit=Listing.Unit.KILOGRAM,
            listing_price=Decimal("10.00"),
            status=Offer.Status.ACCEPTED,
            decided_by=self.farmer,
        )
        self.thread_url = reverse(
            "chat_thread", args=[self.conversation.public_id]
        )

    def test_both_sides_are_offered_a_review(self):
        for user in (self.buyer, self.farmer):
            self.client.force_login(user)
            response = self.client.get(self.thread_url)
            self.assertContains(response, "leave a review")

    def test_reviewed_side_sees_its_rating_instead_of_the_button(self):
        ReviewModel.objects.create(
            offer=self.offer,
            reviewer=self.buyer,
            reviewee=self.farmer,
            role=ReviewModel.Role.SELLER,
            rating=4,
        )
        self.client.force_login(self.buyer)

        response = self.client.get(self.thread_url)

        self.assertContains(response, "You rated")
        self.assertContains(response, "4 ★")
        self.assertNotContains(response, "leave a review")

    def test_thread_shows_the_counterparty_rating_for_its_role(self):
        ReviewModel.objects.create(
            offer=self.offer,
            reviewer=self.farmer,
            reviewee=self.buyer,
            role=ReviewModel.Role.BUYER,
            rating=5,
        )
        self.client.force_login(self.farmer)

        response = self.client.get(self.thread_url)

        self.assertContains(response, "as a buyer")


class OfferPanelRefreshTests(TestCase):
    """The panel is a server fragment the client refetches on a decision."""

    def setUp(self):
        self.farmer = create_farmer("farmer")
        self.buyer = create_buyer("buyer")
        self.stranger = create_buyer("stranger")
        self.listing = create_listing(self.farmer)
        self.conversation = create_conversation(self.listing, self.buyer)
        self.offer = Offer.objects.create(
            conversation=self.conversation,
            buyer=self.buyer,
            unit_price=Decimal("8.00"),
            unit=Listing.Unit.KILOGRAM,
            listing_price=Decimal("10.00"),
        )
        self.panel_url = reverse(
            "chat_offer_panel", args=[self.conversation.public_id]
        )

    def accept(self):
        self.client.force_login(self.farmer)
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(
                reverse(
                    "chat_offer_respond",
                    args=[self.conversation.public_id, self.offer.public_id],
                ),
                {"action": "accept"},
            )

    def test_panel_fragment_shows_the_review_prompt(self):
        self.accept()
        self.client.force_login(self.buyer)

        response = self.client.get(self.panel_url)

        self.assertContains(response, "leave a review")

    def test_panel_fragment_is_for_participants_only(self):
        self.client.force_login(self.stranger)

        self.assertEqual(self.client.get(self.panel_url).status_code, 404)

    def test_accepting_marks_the_frame_as_an_offer(self):
        layer = RecordingLayer()
        with mock.patch("chat.views.get_channel_layer", return_value=layer):
            self.accept()

        payload = layer.calls[0][1]["payload"]
        self.assertEqual(payload["kind"], "offer")


class OfferSentRefreshTests(TestCase):
    """Sending an offer changes the panel, so the open thread is told to refetch."""

    def setUp(self):
        self.farmer = create_farmer("farmer")
        self.buyer = create_buyer("buyer")
        self.listing = create_listing(self.farmer)
        self.conversation = create_conversation(self.listing, self.buyer)

    def test_sending_an_offer_asks_the_thread_to_refresh(self):
        layer = RecordingLayer()
        self.client.force_login(self.buyer)

        with mock.patch("chat.views.get_channel_layer", return_value=layer):
            with self.captureOnCommitCallbacks(execute=True):
                response = self.client.post(
                    reverse(
                        "chat_offer_create",
                        args=[self.conversation.public_id],
                    ),
                    {"unit_price": "8.00", "quantity": "2"},
                )

        self.assertRedirects(
            response,
            reverse("chat_thread", args=[self.conversation.public_id]),
        )
        payload = layer.calls[0][1]["payload"]
        self.assertEqual(payload["type"], "offer")
        self.assertNotIn("body", payload)


class BulkOrderInboxTests(TestCase):
    """A bulk-order inquiry is the farmer's first message."""

    def setUp(self):
        from datetime import timedelta

        self.farmer = create_farmer("bulk-farmer")
        self.buyer = create_buyer("bulk-buyer")

        plain_listing = create_listing(self.farmer, title="Plain cabbage")
        self.plain_thread = create_conversation(plain_listing, self.buyer)

        bulk_listing = create_listing(self.farmer, title="Bulk rice")
        bulk_listing.bulk_order = True
        bulk_listing.save(update_fields=["bulk_order"])
        self.bulk_thread = create_conversation(bulk_listing, self.buyer)

        # The ordinary thread is the newer one, so only the priority can put
        # the bulk thread on top.
        now = timezone.now()
        Conversation.objects.filter(pk=self.plain_thread.pk).update(
            last_message_at=now
        )
        Conversation.objects.filter(pk=self.bulk_thread.pk).update(
            last_message_at=now - timedelta(minutes=5)
        )

    def test_the_farmer_sees_the_bulk_order_first(self):
        self.client.force_login(self.farmer)

        response = self.client.get(reverse("chat"))

        self.assertEqual(
            response.context["conversations"][0].pk, self.bulk_thread.pk
        )
        self.assertContains(response, "Bulk order")

    def test_the_buyer_keeps_plain_recency(self):
        self.client.force_login(self.buyer)

        response = self.client.get(reverse("chat"))

        self.assertEqual(
            response.context["conversations"][0].pk, self.plain_thread.pk
        )

    def test_a_deleted_listing_does_not_break_the_list(self):
        Conversation.objects.filter(pk=self.bulk_thread.pk).update(listing=None)
        self.client.force_login(self.farmer)

        response = self.client.get(reverse("chat"))

        self.assertEqual(response.status_code, 200)

import uuid

from asgiref.sync import sync_to_async
from channels.db import database_sync_to_async
from channels.routing import URLRouter
from channels.testing import WebsocketCommunicator
from django.contrib.auth.models import AnonymousUser
from django.db import IntegrityError, transaction
from django.test import TestCase, TransactionTestCase, override_settings
from django.urls import reverse

from accounts.models import Profile, User
from listings.models import Category, Listing
from listings.tests import create_farmer
from notifications.models import Notification

from .models import Conversation, Message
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

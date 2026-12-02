from datetime import timedelta
from decimal import Decimal
from io import StringIO
from unittest import mock

from django.core import mail
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.forms import ProfileForm
from accounts.models import Profile, User
from chat.models import Conversation, Message, Offer
from listings.models import Category, Listing

from .models import Notification, NotificationDelivery
from .services import (
    notify_listing_expiring,
    notify_new_message,
    notify_new_offer,
)


def create_user(username, role=Profile.Role.BUYER):
    user = User.objects.create_user(
        username,
        email=f"{username}@example.com",
        password="temporary-pass-1",
    )
    user.profile.role = role
    user.profile.save(update_fields=["role"])
    return user


def create_conversation():
    farmer = create_user("farmer", Profile.Role.FARMER)
    buyer = create_user("buyer")
    category, _ = Category.objects.get_or_create(name="Tomato")
    listing = Listing.objects.create(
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
    conversation = Conversation.objects.create(
        listing=listing,
        listing_title=listing.title,
        buyer=buyer,
        farmer=farmer,
    )
    return farmer, buyer, listing, conversation


class NotificationCreationTests(TestCase):
    def setUp(self):
        self.farmer, self.buyer, self.listing, self.conversation = create_conversation()
        self.message = Message.objects.create(
            conversation=self.conversation,
            sender=self.buyer,
            body="Are the tomatoes ripe?\nI can pick up today.",
        )

    def test_creates_one_notification_for_the_recipient(self):
        notify_new_message(self.message.pk)

        notification = Notification.objects.get()
        self.assertEqual(notification.recipient, self.farmer)
        self.assertEqual(notification.actor, self.buyer)
        self.assertEqual(notification.kind, Notification.Kind.MESSAGE)
        self.assertEqual(notification.conversation, self.conversation)
        self.assertEqual(notification.listing, self.listing)
        self.assertEqual(
            notification.url,
            reverse("chat_thread", args=[self.conversation.public_id]),
        )
        self.assertEqual(
            notification.body,
            "Are the tomatoes ripe? I can pick up today.",
        )
        self.assertIn("Tomatoes", notification.title)
        self.assertFalse(
            Notification.objects.filter(recipient=self.buyer).exists()
        )

    def test_a_bulk_order_inquiry_says_so_in_the_title(self):
        self.listing.bulk_order = True
        self.listing.save(update_fields=["bulk_order"])

        notify_new_message(self.message.pk)

        notification = Notification.objects.get()
        self.assertTrue(notification.title.startswith("Bulk order inquiry:"))
        self.assertIn("Tomatoes", notification.title)

    def test_an_ordinary_listing_keeps_the_plain_title(self):
        notify_new_message(self.message.pk)

        notification = Notification.objects.get()
        self.assertFalse(notification.title.startswith("Bulk order inquiry:"))

    def test_a_deleted_listing_still_notifies(self):
        self.conversation.listing = None
        self.conversation.save(update_fields=["listing"])

        notify_new_message(self.message.pk)

        notification = Notification.objects.get()
        self.assertNotIn("Bulk order inquiry", notification.title)

    def test_queues_one_email_delivery(self):
        notify_new_message(self.message.pk)

        delivery = NotificationDelivery.objects.get()
        self.assertEqual(delivery.channel, NotificationDelivery.Channel.EMAIL)
        self.assertEqual(delivery.status, NotificationDelivery.Status.PENDING)
        self.assertEqual(
            delivery.dedupe_key,
            f"chat:{self.conversation.pk}",
        )

    def test_email_opt_out_keeps_the_in_app_notification(self):
        self.farmer.profile.email_notifications = False
        self.farmer.profile.save(update_fields=["email_notifications"])

        notify_new_message(self.message.pk)

        self.assertTrue(
            Notification.objects.filter(recipient=self.farmer).exists()
        )
        self.assertEqual(NotificationDelivery.objects.count(), 0)

    def test_second_message_coalesces_the_email_but_not_the_notification(self):
        notify_new_message(self.message.pk)
        second = Message.objects.create(
            conversation=self.conversation,
            sender=self.buyer,
            body="Still there?",
        )

        notify_new_message(second.pk)

        self.assertEqual(
            Notification.objects.filter(recipient=self.farmer).count(),
            2,
        )
        self.assertEqual(NotificationDelivery.objects.count(), 1)

    def test_email_is_queued_again_after_the_coalesce_window(self):
        notify_new_message(self.message.pk)
        NotificationDelivery.objects.update(
            created_at=timezone.now() - timedelta(minutes=11)
        )
        second = Message.objects.create(
            conversation=self.conversation,
            sender=self.buyer,
            body="Still there?",
        )

        notify_new_message(second.pk)

        self.assertEqual(NotificationDelivery.objects.count(), 2)

    def test_notification_keeps_the_thread_link_after_listing_deletion(self):
        notify_new_message(self.message.pk)
        url = Notification.objects.get().url

        self.listing.delete()

        notification = Notification.objects.get()
        self.assertIsNone(notification.listing)
        self.assertEqual(notification.url, url)

    def test_inactive_recipient_gets_nothing(self):
        self.farmer.is_active = False
        self.farmer.save(update_fields=["is_active"])

        self.assertIsNone(notify_new_message(self.message.pk))
        self.assertEqual(Notification.objects.count(), 0)
        self.assertEqual(NotificationDelivery.objects.count(), 0)

    def test_missing_message_is_ignored(self):
        self.assertIsNone(notify_new_message(999999))
        self.assertEqual(Notification.objects.count(), 0)


class SendNotificationEmailsCommandTests(TestCase):
    def setUp(self):
        self.farmer, self.buyer, self.listing, self.conversation = create_conversation()
        message = Message.objects.create(
            conversation=self.conversation,
            sender=self.buyer,
            body="Are the tomatoes ripe?",
        )
        notify_new_message(message.pk)
        self.delivery = NotificationDelivery.objects.get()

    def run_command(self, **options):
        output = StringIO()
        call_command(
            "send_notification_emails",
            stdout=output,
            stderr=output,
            **options,
        )
        return output.getvalue()

    def test_sends_the_email_and_marks_it_sent(self):
        self.run_command()

        self.delivery.refresh_from_db()
        self.assertEqual(self.delivery.status, NotificationDelivery.Status.SENT)
        self.assertIsNotNone(self.delivery.sent_at)
        self.assertEqual(len(mail.outbox), 1)

        email = mail.outbox[0]
        self.assertEqual(email.to, [self.farmer.email])
        self.assertIn("Tomatoes", email.subject)
        self.assertIn("Are the tomatoes ripe?", email.body)
        self.assertIn(str(self.conversation.public_id), email.body)
        self.assertIn("Turn these emails off in your profile", email.body)

    def test_failure_stays_pending_and_schedules_a_retry(self):
        with mock.patch(
            "notifications.services.send_mail",
            side_effect=RuntimeError("smtp down"),
        ):
            self.run_command()

        self.delivery.refresh_from_db()
        self.assertEqual(
            self.delivery.status,
            NotificationDelivery.Status.PENDING,
        )
        self.assertEqual(self.delivery.attempts, 1)
        self.assertIsNotNone(self.delivery.next_attempt_at)
        self.assertIn("smtp down", self.delivery.last_error)

    def test_third_failure_marks_the_delivery_failed(self):
        for _ in range(3):
            NotificationDelivery.objects.update(next_attempt_at=None)
            with mock.patch(
                "notifications.services.send_mail",
                side_effect=RuntimeError("smtp down"),
            ):
                self.run_command()

        self.delivery.refresh_from_db()
        self.assertEqual(
            self.delivery.status,
            NotificationDelivery.Status.FAILED,
        )
        self.assertEqual(self.delivery.attempts, 3)
        self.assertIsNone(self.delivery.next_attempt_at)

    def test_dry_run_sends_nothing(self):
        output = self.run_command(dry_run=True)

        self.assertIn("[dry-run]", output)
        self.assertEqual(len(mail.outbox), 0)
        self.delivery.refresh_from_db()
        self.assertEqual(
            self.delivery.status,
            NotificationDelivery.Status.PENDING,
        )

    def test_a_delivery_that_is_not_due_yet_is_skipped(self):
        NotificationDelivery.objects.update(
            next_attempt_at=timezone.now() + timedelta(minutes=5)
        )

        self.run_command()

        self.assertEqual(len(mail.outbox), 0)
        self.delivery.refresh_from_db()
        self.assertEqual(
            self.delivery.status,
            NotificationDelivery.Status.PENDING,
        )


class OfferNotificationTests(TestCase):
    def setUp(self):
        self.farmer, self.buyer, self.listing, self.conversation = create_conversation()
        self.listing.price = Decimal("100.00")
        self.listing.save(update_fields=["price"])
        self.offer = Offer.objects.create(
            conversation=self.conversation,
            buyer=self.buyer,
            unit_price=Decimal("20.00"),
            unit="kg",
            listing_price=self.listing.price,
        )

    def test_low_offer_notification_warns_the_farmer(self):
        notify_new_offer(self.offer.pk)

        notification = Notification.objects.get()
        self.assertEqual(notification.recipient, self.farmer)
        self.assertEqual(notification.actor, self.buyer)
        self.assertEqual(notification.kind, Notification.Kind.OFFER)
        self.assertIn("20% of your ₱100.00 asking price", notification.body)
        self.assertIn(
            "Offered price extremely low, kindly consider your next action.",
            notification.body,
        )
        self.assertEqual(
            NotificationDelivery.objects.get().dedupe_key,
            f"offer:{self.conversation.pk}",
        )

    def test_offer_email_uses_the_offer_template(self):
        notify_new_offer(self.offer.pk)

        call_command("send_notification_emails", stdout=StringIO())

        email = mail.outbox[0]
        self.assertEqual(email.to, [self.farmer.email])
        self.assertIn("made an offer on your listing", email.body)
        self.assertIn(str(self.conversation.public_id), email.body)

    def test_message_email_keeps_the_message_template(self):
        notify_new_message(
            Message.objects.create(
                conversation=self.conversation,
                sender=self.buyer,
                body="hello",
            ).pk
        )

        call_command("send_notification_emails", stdout=StringIO())

        self.assertIn("sent you a message", mail.outbox[0].body)


class ListingExpiryNotificationTests(TestCase):
    def setUp(self):
        self.farmer, self.buyer, self.listing, self.conversation = (
            create_conversation()
        )

    def test_the_reminder_points_the_farmer_at_their_listings(self):
        notification = notify_listing_expiring(self.listing.pk)

        self.assertEqual(notification.recipient, self.farmer)
        self.assertEqual(
            notification.kind, Notification.Kind.LISTING_EXPIRY
        )
        self.assertIn(self.listing.title, notification.title)
        self.assertIn("will leave the market on", notification.body)
        self.assertEqual(notification.url, reverse("my_listings"))
        delivery = NotificationDelivery.objects.get()
        self.assertTrue(
            delivery.dedupe_key.startswith(
                f"listing-expiry:{self.listing.pk}:"
            )
        )

    def test_a_second_run_does_not_repeat_the_reminder(self):
        notify_listing_expiring(self.listing.pk)

        self.assertIsNone(notify_listing_expiring(self.listing.pk))
        self.assertEqual(Notification.objects.count(), 1)

    def test_saving_the_listing_starts_a_new_warning(self):
        notify_listing_expiring(self.listing.pk)
        # The owner saved (or restored) the listing after the reminder.
        Listing.objects.filter(pk=self.listing.pk).update(
            updated_at=timezone.now() + timedelta(minutes=1)
        )

        reminder = notify_listing_expiring(self.listing.pk)

        self.assertIsNotNone(reminder)
        self.assertEqual(Notification.objects.count(), 2)

    def test_an_inactive_farmer_gets_no_reminder(self):
        User.objects.filter(pk=self.farmer.pk).update(is_active=False)

        self.assertIsNone(notify_listing_expiring(self.listing.pk))
        self.assertFalse(Notification.objects.exists())

    def test_the_expiry_email_uses_the_expiry_template(self):
        notify_listing_expiring(self.listing.pk)

        call_command("send_notification_emails", stdout=StringIO())

        email = mail.outbox[0]
        self.assertEqual(email.to, [self.farmer.email])
        self.assertIn("expires soon", email.subject)
        self.assertIn("Turn these emails off", email.body)
        self.assertIn(reverse("my_listings"), email.body)


class NotificationsViewTests(TestCase):
    def setUp(self):
        self.farmer, self.buyer, self.listing, self.conversation = create_conversation()

    def make_notification(self, recipient, title="New message", read_at=None):
        return Notification.objects.create(
            recipient=recipient,
            kind=Notification.Kind.MESSAGE,
            title=title,
            body="A short preview.",
            url="/chat/",
            read_at=read_at,
        )

    def test_notifications_requires_login(self):
        response = self.client.get(reverse("notifications"))

        self.assertRedirects(
            response,
            f"{reverse('account_login')}?next={reverse('notifications')}",
        )

    def test_lists_only_the_signed_in_users_notifications(self):
        self.make_notification(self.farmer, title="For the farmer")
        self.make_notification(self.buyer, title="For the buyer")
        self.client.force_login(self.farmer)

        response = self.client.get(reverse("notifications"))

        self.assertContains(response, "For the farmer")
        self.assertNotContains(response, "For the buyer")

    def test_opening_the_page_marks_your_notifications_read(self):
        mine = self.make_notification(self.farmer)
        theirs = self.make_notification(self.buyer)
        self.client.force_login(self.farmer)

        self.client.get(reverse("notifications"))

        mine.refresh_from_db()
        theirs.refresh_from_db()
        self.assertIsNotNone(mine.read_at)
        self.assertIsNone(theirs.read_at)

    def test_opening_one_page_marks_only_that_page_read(self):
        for index in range(25):
            self.make_notification(self.farmer, title=f"Notification {index}")
        self.client.force_login(self.farmer)

        response = self.client.get(reverse("notifications"))

        self.assertEqual(len(response.context["notifications"]), 24)
        self.assertEqual(
            Notification.objects.filter(
                recipient=self.farmer,
                read_at__isnull=True,
            ).count(),
            1,
        )

        second = self.client.get(reverse("notifications"), {"page": 2})
        self.assertEqual(len(second.context["notifications"]), 1)
        self.assertEqual(
            Notification.objects.filter(
                recipient=self.farmer,
                read_at__isnull=True,
            ).count(),
            0,
        )

    def test_empty_state(self):
        self.client.force_login(self.farmer)

        response = self.client.get(reverse("notifications"))

        self.assertContains(response, "No notifications yet.")

    def test_navigation_shows_the_unread_count_and_clears_it(self):
        self.make_notification(self.farmer)
        self.make_notification(self.farmer)
        self.client.force_login(self.farmer)

        response = self.client.get(reverse("listings"))
        self.assertEqual(response.context["unread_notifications_count"], 2)
        self.assertContains(response, "Notifications")

        self.client.get(reverse("notifications"))

        response = self.client.get(reverse("listings"))
        self.assertEqual(response.context["unread_notifications_count"], 0)

    def test_anonymous_visitors_do_not_see_the_notifications_link(self):
        response = self.client.get(reverse("listings"))

        self.assertEqual(response.context["unread_notifications_count"], 0)
        self.assertNotContains(response, f'href="{reverse("notifications")}"')


class NotificationPreferenceFormTests(TestCase):
    def test_profile_form_exposes_the_email_notification_toggle(self):
        user = create_user("form-user")

        form = ProfileForm(instance=user.profile)

        self.assertIn("email_notifications", form.fields)
        self.assertTrue(form["email_notifications"].value())

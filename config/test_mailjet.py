"""The Mailjet backend: payload shape, failures, and Django's message types."""

from unittest import mock

import requests
from django.core.mail import EmailMessage, EmailMultiAlternatives
from django.test import SimpleTestCase

from config.mailjet import ENDPOINT, MailjetEmailBackend, MailjetError


class FakeResponse:
    def __init__(self, status_code=200, payload=None, text=""):
        self.status_code = status_code
        self._payload = payload if payload is not None else {"Messages": [{"Status": "success"}]}
        self.text = text

    def json(self):
        return self._payload


class MailjetBackendTests(SimpleTestCase):
    def backend(self, **kwargs):
        return MailjetEmailBackend(
            api_key="public-key",
            secret_key="private-key",
            from_email="AgriCommerce <farm@example.com>",
            **kwargs,
        )

    def message(self):
        message = EmailMultiAlternatives(
            "Verify your email",
            "Plain part with https://example.com/verify/",
            "AgriCommerce <farm@example.com>",
            ["buyer@example.com"],
            reply_to=["help@example.com"],
        )
        message.attach_alternative("<p>HTML part</p>", "text/html")
        return message

    def test_posts_the_documented_payload(self):
        with mock.patch(
            "config.mailjet.requests.post", return_value=FakeResponse()
        ) as post:
            sent = self.backend().send_messages([self.message()])

        self.assertEqual(sent, 1)
        args, kwargs = post.call_args
        self.assertEqual(args[0], ENDPOINT)
        self.assertEqual(kwargs["auth"], ("public-key", "private-key"))
        self.assertEqual(kwargs["timeout"], 10)

        payload = kwargs["json"]["Messages"][0]
        self.assertEqual(
            payload["From"], {"Email": "farm@example.com", "Name": "AgriCommerce"}
        )
        self.assertEqual(payload["To"], [{"Email": "buyer@example.com"}])
        self.assertEqual(payload["Subject"], "Verify your email")
        self.assertEqual(payload["TextPart"], "Plain part with https://example.com/verify/")
        self.assertEqual(payload["HTMLPart"], "<p>HTML part</p>")
        self.assertEqual(payload["ReplyTo"], [{"Email": "help@example.com"}])

    def test_html_only_message_sends_html_part(self):
        message = EmailMessage(
            "Password changed",
            "<p>Done.</p>",
            "farm@example.com",
            ["buyer@example.com"],
        )
        message.content_subtype = "html"

        with mock.patch(
            "config.mailjet.requests.post", return_value=FakeResponse()
        ) as post:
            self.backend().send_messages([message])

        payload = post.call_args.kwargs["json"]["Messages"][0]
        self.assertEqual(payload["HTMLPart"], "<p>Done.</p>")
        self.assertNotIn("TextPart", payload)

    def test_an_http_error_raises(self):
        with mock.patch(
            "config.mailjet.requests.post",
            return_value=FakeResponse(400, {}, "sender not validated"),
        ):
            with self.assertRaises(MailjetError):
                self.backend().send_messages([self.message()])

    def test_a_rejected_message_raises(self):
        refused = {
            "Messages": [
                {
                    "Status": "error",
                    "Errors": [{"ErrorMessage": "Sender address is not validated"}],
                }
            ]
        }
        with mock.patch(
            "config.mailjet.requests.post", return_value=FakeResponse(200, refused)
        ):
            with self.assertRaises(MailjetError):
                self.backend().send_messages([self.message()])

    def test_a_network_error_raises(self):
        with mock.patch(
            "config.mailjet.requests.post",
            side_effect=requests.ConnectionError("name resolution failed"),
        ):
            with self.assertRaises(MailjetError):
                self.backend().send_messages([self.message()])

    def test_fail_silently_stays_quiet(self):
        with mock.patch(
            "config.mailjet.requests.post",
            return_value=FakeResponse(500, {}, "boom"),
        ):
            sent = self.backend(fail_silently=True).send_messages([self.message()])

        self.assertEqual(sent, 0)

    def test_an_empty_batch_sends_nothing(self):
        with mock.patch("config.mailjet.requests.post") as post:
            self.assertEqual(self.backend().send_messages([]), 0)

        post.assert_not_called()

    def test_attachments_are_base64_encoded(self):
        message = self.message()
        message.attach("invoice.txt", b"total 10", "text/plain")

        with mock.patch(
            "config.mailjet.requests.post", return_value=FakeResponse()
        ) as post:
            self.backend().send_messages([message])

        attachment = post.call_args.kwargs["json"]["Messages"][0]["Attachments"][0]
        self.assertEqual(attachment["Filename"], "invoice.txt")
        self.assertEqual(attachment["ContentType"], "text/plain")
        self.assertEqual(attachment["Base64Content"], "dG90YWwgMTA=")

"""Send Django email through Mailjet's HTTPS API.

Render's free web services block outbound SMTP (ports 25, 465 and 587), so
production mail has to leave over port 443. This backend implements the small
part of Django's email API the app uses — text and HTML alternatives, reply-to,
cc/bcc and attachments — against ``https://api.mailjet.com/v3.1/send``.

``config.settings`` selects it when ``MAILJET_API_KEY`` and
``MAILJET_SECRET_KEY`` are both set; otherwise the SMTP backend (production) or
the console backend (DEBUG) is used, so local development and tests are
unchanged.
"""

import base64
import logging
from email.utils import parseaddr

import requests
from django.conf import settings
from django.core.mail.backends.base import BaseEmailBackend

logger = logging.getLogger("accounts.mail")

ENDPOINT = "https://api.mailjet.com/v3.1/send"


class MailjetError(RuntimeError):
    """A message the API refused, or an answer that carried an error."""


def _address(value):
    """Turn ``"Name <user@example.com>"`` into Mailjet's address object."""

    name, email = parseaddr(value or "")
    if not email:
        raise MailjetError("An email address is missing a usable mailbox.")
    address = {"Email": email}
    if name:
        address["Name"] = name
    return address


class MailjetEmailBackend(BaseEmailBackend):
    """Django email backend for the Mailjet Send API v3.1."""

    def __init__(
        self,
        api_key=None,
        secret_key=None,
        from_email=None,
        timeout=10,
        **kwargs,
    ):
        super().__init__(**kwargs)
        self.api_key = api_key or ""
        self.secret_key = secret_key or ""
        self.from_email = from_email or settings.DEFAULT_FROM_EMAIL
        self.timeout = timeout

    def send_messages(self, email_messages):
        """Send every message in one API call and return how many succeeded."""

        if not email_messages:
            return 0

        payload = {"Messages": [self._message(message) for message in email_messages]}
        try:
            response = requests.post(
                ENDPOINT,
                auth=(self.api_key, self.secret_key),
                json=payload,
                timeout=self.timeout,
            )
        except requests.RequestException as error:
            if self.fail_silently:
                logger.warning("Mailjet request failed: %s", error)
                return 0
            raise MailjetError(f"Mailjet request failed: {error}") from error

        if response.status_code != 200:
            detail = response.text[:300]
            if self.fail_silently:
                logger.warning("Mailjet answered %s: %s", response.status_code, detail)
                return 0
            raise MailjetError(f"Mailjet answered {response.status_code}: {detail}")

        results = response.json().get("Messages", [])
        failed = [result for result in results if result.get("Status") != "success"]
        if failed:
            detail = failed[0].get("Errors") or failed[0]
            if self.fail_silently:
                logger.warning("Mailjet refused a message: %s", detail)
                return len(results) - len(failed)
            raise MailjetError(f"Mailjet refused a message: {detail}")
        return len(results)

    def _message(self, message):
        entry = {
            "From": _address(message.from_email or self.from_email),
            "Subject": message.subject,
        }
        if message.to:
            entry["To"] = [_address(address) for address in message.to]
        if message.cc:
            entry["Cc"] = [_address(address) for address in message.cc]
        if message.bcc:
            entry["Bcc"] = [_address(address) for address in message.bcc]
        if message.reply_to:
            entry["ReplyTo"] = [_address(address) for address in message.reply_to]

        text, html = self._parts(message)
        if text:
            entry["TextPart"] = text
        if html:
            entry["HTMLPart"] = html
        if not text and not html:
            raise MailjetError("A message needs a text or HTML body.")

        headers = getattr(message, "extra_headers", None)
        if headers:
            entry["Headers"] = dict(headers)

        attachments = getattr(message, "attachments", None) or []
        if attachments:
            entry["Attachments"] = [self._attachment(item) for item in attachments]
        return entry

    @staticmethod
    def _parts(message):
        """Split a Django message into its plain-text and HTML bodies."""

        text, html = "", ""
        if getattr(message, "content_subtype", "plain") == "html":
            html = message.body
        else:
            text = message.body
        for content, mimetype in getattr(message, "alternatives", None) or []:
            if mimetype == "text/html":
                html = content
            elif mimetype == "text/plain" and not text:
                text = content
        return text, html

    @staticmethod
    def _attachment(attachment):
        content = attachment.content
        if isinstance(content, str):
            content = content.encode()
        return {
            "ContentType": attachment.mimetype,
            "Filename": attachment.filename,
            "Base64Content": base64.b64encode(content).decode("ascii"),
        }

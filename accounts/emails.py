"""Account email, as a text part plus an HTML part.

The three security mails used to be literal strings inside ``accounts/views.py``.
They are templates now, so their wording, button and footer stay in step with
the rest of the product's mail instead of drifting apart.
"""

from django.conf import settings
from django.core.mail import EmailMultiAlternatives
from django.template.loader import render_to_string


def from_address():
    """The configured sender, with a fallback for a fresh checkout."""

    return settings.DEFAULT_FROM_EMAIL or "no-reply@localhost"


def send_account_email(subject, to, text_template, html_template, context=None):
    """Render both parts and send them as one multipart message.

    The text part is never optional: a client without HTML support still has to
    read a complete message, and a text alternative keeps spam scores down.
    """

    context = dict(context or {})
    message = EmailMultiAlternatives(
        subject,
        render_to_string(text_template, context),
        from_address(),
        [to],
    )
    message.attach_alternative(render_to_string(html_template, context), "text/html")
    message.send(fail_silently=False)

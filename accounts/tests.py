import io
import re
import shutil
import tempfile
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest import mock
from urllib.parse import urlparse

from allauth.account.models import EmailAddress
from allauth.core import context as allauth_context
from allauth.mfa.totp.internal.auth import TOTP
from allauth.socialaccount.forms import SignupForm as AllauthSocialSignupForm
from allauth.socialaccount.models import SocialAccount, SocialLogin
from django.conf import settings
from django.contrib import admin
from django.contrib.auth import get_user_model
from django.contrib.auth.models import AnonymousUser
from django.contrib.messages import constants as message_constants
from django.contrib.messages.api import add_message
from django.contrib.messages.storage.cookie import CookieStorage
from django.template.loader import render_to_string
from django.core import mail
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.core.files.base import ContentFile
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import IntegrityError, transaction
from django.http import HttpResponseRedirect
from django.test import RequestFactory, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from PIL import Image

from config.tests import flash_stack_state

from . import usernames
from .adapters import AccountAdapter, SocialAccountAdapter
from .backends import ProfileModelBackend
from .forms import (
    ProfileForm,
    SOCIAL_SIGNUP_ROLE_SESSION_KEY,
    SocialSignupForm,
)
from .models import Follow, Profile, UsernameHistory, User


def image_bytes():
    buffer = io.BytesIO()
    Image.new("RGB", (20, 20), "green").save(buffer, format="PNG")
    return buffer.getvalue()


def enable_totp(user):
    """Enroll the user through allauth's own activation helper."""

    return TOTP.activate(user, "JBSWY3DPEHPK3PXP").instance


class UserModelTests(TestCase):
    def test_custom_user_model_is_active(self):
        self.assertIs(get_user_model(), User)
        self.assertTrue(User._meta.get_field("email").unique)

    def test_profile_is_created_once_per_user(self):
        user = User.objects.create_user(
            "buyer", email="buyer@example.com", password="temporary-pass-1"
        )

        self.assertEqual(user.profile.role, Profile.Role.BUYER)

        Profile.objects.get_or_create(user=user)
        self.assertEqual(Profile.objects.filter(user=user).count(), 1)

    def test_duplicate_email_is_rejected(self):
        User.objects.create_user(
            "first", email="same@example.com", password="temporary-pass-1"
        )

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                User.objects.create_user(
                    "second", email="same@example.com", password="temporary-pass-1"
                )

    def test_case_only_duplicate_email_is_rejected(self):
        User.objects.create_user(
            "email-first",
            email="case@example.com",
            password="temporary-pass-1",
        )

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                User.objects.create_user(
                    "email-second",
                    email="CASE@example.com",
                    password="temporary-pass-1",
                )

    def test_username_changed_at_starts_empty(self):
        user = User.objects.create_user(
            "never-changed",
            email="never@example.com",
            password="temporary-pass-1",
        )

        self.assertIsNone(user.username_changed_at)

    def test_case_only_duplicate_username_is_rejected(self):
        User.objects.create_user(
            "CaseUser",
            email="first-case@example.com",
            password="temporary-pass-1",
        )

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                User.objects.create_user(
                    "caseuser",
                    email="second-case@example.com",
                    password="temporary-pass-1",
                )


class ProfileModelBackendTests(TestCase):
    def test_session_user_loads_profile_in_the_same_query(self):
        user = User.objects.create_user(
            "backend-user",
            email="backend@example.com",
            password="temporary-pass-1",
        )
        user.profile.role = Profile.Role.FARMER
        user.profile.save(update_fields=["role"])

        loaded = ProfileModelBackend().get_user(user.pk)

        self.assertEqual(loaded.pk, user.pk)
        with self.assertNumQueries(0):
            self.assertEqual(loaded.profile.role, Profile.Role.FARMER)

    def test_inactive_user_is_rejected(self):
        user = User.objects.create_user(
            "inactive-user",
            email="inactive@example.com",
            password="temporary-pass-1",
            is_active=False,
        )

        self.assertIsNone(ProfileModelBackend().get_user(user.pk))


class UsernameHistoryTests(TestCase):
    password = "temporary-pass-1"

    def setUp(self):
        self.user = User.objects.create_user(
            "farmer_jane",
            email="jane@example.com",
            password=self.password,
        )
        self.admin_user = User.objects.create_superuser(
            "support-admin",
            email="admin@example.com",
            password=self.password,
        )

    def test_history_records_old_and_new_handles(self):
        entry = UsernameHistory.objects.create(
            user=self.user,
            old_username="farmer_jane",
            new_username="jane_grows",
            changed_by=self.admin_user,
            reason=UsernameHistory.Reason.USER,
        )

        self.assertEqual(str(entry), "farmer_jane -> jane_grows")
        self.assertEqual(list(self.user.username_history.all()), [entry])

    def test_deleting_user_removes_history(self):
        UsernameHistory.objects.create(
            user=self.user,
            old_username="farmer_jane",
            new_username="jane_grows",
        )

        self.user.delete()

        self.assertFalse(UsernameHistory.objects.exists())

    def test_deleting_actor_keeps_history(self):
        entry = UsernameHistory.objects.create(
            user=self.user,
            old_username="farmer_jane",
            new_username="jane_grows",
            changed_by=self.admin_user,
            reason=UsernameHistory.Reason.ADMIN,
        )

        self.admin_user.delete()
        entry.refresh_from_db()

        self.assertIsNone(entry.changed_by)
        self.assertEqual(entry.reason, UsernameHistory.Reason.ADMIN)

    def test_history_admin_is_read_only(self):
        model_admin = admin.site._registry[UsernameHistory]
        request = RequestFactory().get("/admin/")
        request.user = self.admin_user

        self.assertFalse(model_admin.has_add_permission(request))
        self.assertFalse(model_admin.has_change_permission(request))
        self.assertFalse(model_admin.has_delete_permission(request))


class UsernamePolicyTests(TestCase):
    def test_normalizes_case_and_whitespace(self):
        self.assertEqual(
            usernames.normalize_username("  Farmer_Jane "),
            "farmer_jane",
        )

    def test_accepts_valid_handles(self):
        for value in ("farmer_jane", "a1b", "user-1234abcd", "x" * 30):
            with self.subTest(value=value):
                self.assertEqual(usernames.validate_username(value), value)

    def test_rejects_lengths_outside_bounds(self):
        for value in ("ab", "x" * 31):
            with self.subTest(value=value):
                with self.assertRaisesMessage(
                    ValidationError, "between 3 and 30"
                ):
                    usernames.validate_username(value)

    def test_rejects_invalid_characters_and_edges(self):
        values = (
            "-farmer",
            "farmer-",
            "farmer jane",
            "farmer@example.com",
            "fármer",
            "farmer.jane",
            "farmer+name",
        )

        for value in values:
            with self.subTest(value=value):
                with self.assertRaises(ValidationError):
                    usernames.validate_username(value)

    def test_rejects_reserved_names_case_insensitively(self):
        for value in ("Admin", "SUPPORT", "marketplace"):
            with self.subTest(value=value):
                with self.assertRaisesMessage(ValidationError, "reserved"):
                    usernames.validate_username(value)


class GeneratedUsernameTests(TestCase):
    def test_generated_handle_follows_policy_and_skips_collisions(self):
        User.objects.create_user(
            "user-deadbeef",
            email="taken@example.com",
            password="temporary-pass-1",
        )

        with mock.patch(
            "accounts.usernames.secrets.token_hex",
            side_effect=["deadbeef", "cafebabe"],
        ):
            handle = usernames.generate_username()

        self.assertEqual(handle, "user-cafebabe")
        self.assertEqual(usernames.validate_username(handle), handle)


class AccountAdapterTests(TestCase):
    def test_clean_username_normalizes_and_accepts(self):
        self.assertEqual(
            AccountAdapter().clean_username("  Farmer_Jane "),
            "farmer_jane",
        )

    def test_clean_username_rejects_taken_handle_ignoring_case(self):
        User.objects.create_user(
            "farmer_jane",
            email="jane@example.com",
            password="temporary-pass-1",
        )

        with self.assertRaisesMessage(ValidationError, "already taken"):
            AccountAdapter().clean_username("Farmer_Jane")

    def test_clean_username_shallow_skips_uniqueness(self):
        User.objects.create_user(
            "farmer_jane",
            email="jane@example.com",
            password="temporary-pass-1",
        )

        self.assertEqual(
            AccountAdapter().clean_username("Farmer_Jane", shallow=True),
            "farmer_jane",
        )

    def test_generate_unique_username_uses_neutral_handle(self):
        with mock.patch(
            "accounts.adapters.usernames.generate_username",
            return_value="user-1a2b3c4d",
        ) as generate:
            handle = AccountAdapter().generate_unique_username(
                ["Jane", "jane@example.com"]
            )

        self.assertEqual(handle, "user-1a2b3c4d")
        generate.assert_called_once_with()


class UsernameChangeTests(TestCase):
    password = "temporary-pass-1"

    def setUp(self):
        self.user = User.objects.create_user(
            "old_handle",
            email="user@example.com",
            password=self.password,
        )
        self.client.force_login(self.user)

    def test_requires_login(self):
        self.client.logout()

        response = self.client.get(reverse("username_change"))

        self.assertRedirects(
            response,
            f"{reverse('account_login')}?next={reverse('username_change')}",
        )

    def test_page_shows_current_username_and_form(self):
        response = self.client.get(reverse("username_change"))

        self.assertContains(response, "old_handle")
        self.assertContains(response, "Save username")

    def test_profile_shows_username_and_cooldown(self):
        self.user.username_changed_at = timezone.now()
        self.user.save(update_fields=["username_changed_at"])

        response = self.client.get(reverse("profile"))

        self.assertContains(response, "@old_handle")
        self.assertContains(response, "Next change")

    def test_first_change_is_immediate_and_creates_history(self):
        response = self.client.post(
            reverse("username_change"),
            {"username": " Farmer_Jane "},
        )

        self.assertRedirects(response, reverse("profile"))
        self.user.refresh_from_db()
        self.assertEqual(self.user.username, "farmer_jane")
        self.assertIsNotNone(self.user.username_changed_at)

        entry = UsernameHistory.objects.get(user=self.user)
        self.assertEqual(entry.old_username, "old_handle")
        self.assertEqual(entry.new_username, "farmer_jane")
        self.assertEqual(entry.changed_by, self.user)
        self.assertEqual(entry.reason, UsernameHistory.Reason.USER)

    def test_second_change_waits_for_cooldown(self):
        self.user.username_changed_at = timezone.now() - timedelta(days=1)
        self.user.save(update_fields=["username_changed_at"])

        response = self.client.post(
            reverse("username_change"),
            {"username": "too_soon"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "You can change your username again on")
        self.user.refresh_from_db()
        self.assertEqual(self.user.username, "old_handle")
        self.assertFalse(UsernameHistory.objects.exists())

    def test_change_is_allowed_after_cooldown(self):
        self.user.username_changed_at = timezone.now() - timedelta(days=8)
        self.user.save(update_fields=["username_changed_at"])

        response = self.client.post(
            reverse("username_change"),
            {"username": "allowed_now"},
        )

        self.assertRedirects(response, reverse("profile"))
        self.user.refresh_from_db()
        self.assertEqual(self.user.username, "allowed_now")
        self.assertEqual(UsernameHistory.objects.count(), 1)

    def test_staff_bypass_cooldown(self):
        self.user.is_staff = True
        self.user.username_changed_at = timezone.now()
        self.user.save(update_fields=["is_staff", "username_changed_at"])
        enable_totp(self.user)

        response = self.client.post(
            reverse("username_change"),
            {"username": "staff_handle"},
        )

        self.assertRedirects(response, reverse("profile"))
        self.user.refresh_from_db()
        self.assertEqual(self.user.username, "staff_handle")
        self.assertEqual(UsernameHistory.objects.count(), 1)

    def test_rejects_same_username(self):
        response = self.client.post(
            reverse("username_change"),
            {"username": "OLD_HANDLE"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "That is already your username.")
        self.assertFalse(UsernameHistory.objects.exists())

    def test_rejects_duplicate_username(self):
        User.objects.create_user(
            "taken_handle",
            email="taken@example.com",
            password=self.password,
        )

        response = self.client.post(
            reverse("username_change"),
            {"username": "Taken_Handle"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "That username is already taken.")
        self.user.refresh_from_db()
        self.assertEqual(self.user.username, "old_handle")

    def test_rejects_invalid_and_reserved_usernames(self):
        cases = (
            ("bad name", "Start and end with a letter or number."),
            ("support", "That username is reserved."),
        )

        for value, message in cases:
            with self.subTest(value=value):
                response = self.client.post(
                    reverse("username_change"),
                    {"username": value},
                )
                self.assertEqual(response.status_code, 200)
                self.assertContains(response, message)

        self.user.refresh_from_db()
        self.assertEqual(self.user.username, "old_handle")


class AdminUsernameChangeTests(TestCase):
    password = "temporary-pass-1"

    def setUp(self):
        self.admin_user = User.objects.create_superuser(
            "support-admin",
            email="admin@example.com",
            password=self.password,
        )
        self.user = User.objects.create_user(
            "farmer_jane",
            email="jane@example.com",
            password=self.password,
        )
        self.model_admin = admin.site._registry[User]
        self.request = RequestFactory().post("/admin/accounts/user/")
        self.request.user = self.admin_user

    def test_admin_form_rejects_invalid_handles(self):
        form = self.model_admin.form(instance=self.user)

        form.cleaned_data = {"username": "support"}
        with self.assertRaisesMessage(ValidationError, "reserved"):
            form.clean_username()

        User.objects.create_user(
            "taken_handle",
            email="taken@example.com",
            password=self.password,
        )
        form.cleaned_data = {"username": "Taken_Handle"}
        with self.assertRaisesMessage(ValidationError, "already taken"):
            form.clean_username()

    def test_admin_change_logs_history_and_resets_cooldown(self):
        self.user.username_changed_at = timezone.now() - timedelta(days=1)
        self.user.save(update_fields=["username_changed_at"])

        obj = User.objects.get(pk=self.user.pk)
        obj.username = "jane_grows"
        self.model_admin.save_model(self.request, obj, form=None, change=True)

        self.user.refresh_from_db()
        self.assertEqual(self.user.username, "jane_grows")
        self.assertGreater(
            self.user.username_changed_at,
            timezone.now() - timedelta(seconds=5),
        )

        entry = UsernameHistory.objects.get(user=self.user)
        self.assertEqual(entry.old_username, "farmer_jane")
        self.assertEqual(entry.new_username, "jane_grows")
        self.assertEqual(entry.changed_by, self.admin_user)
        self.assertEqual(entry.reason, UsernameHistory.Reason.ADMIN)

    def test_admin_change_bypasses_active_cooldown(self):
        self.user.username_changed_at = timezone.now()
        self.user.save(update_fields=["username_changed_at"])

        obj = User.objects.get(pk=self.user.pk)
        obj.username = "admin_override"
        self.model_admin.save_model(self.request, obj, form=None, change=True)

        self.user.refresh_from_db()
        self.assertEqual(self.user.username, "admin_override")
        self.assertEqual(UsernameHistory.objects.count(), 1)

    def test_admin_save_without_username_change_does_not_log(self):
        obj = User.objects.get(pk=self.user.pk)

        self.model_admin.save_model(self.request, obj, form=None, change=True)

        self.assertFalse(UsernameHistory.objects.exists())
        self.user.refresh_from_db()
        self.assertIsNone(self.user.username_changed_at)


class AuthPageTests(TestCase):
    def test_auth_pages_render(self):
        pages = {
            "account_login": "Sign In",
            "account_signup": "Signup",
            "account_reset_password": "Password Reset",
        }

        for url_name, title in pages.items():
            with self.subTest(url_name=url_name):
                response = self.client.get(reverse(url_name))
                self.assertEqual(response.status_code, 200)
                self.assertContains(response, title)


class SignupFlowTests(TestCase):
    password = "temporary-pass-1"

    def test_signup_page_offers_both_account_types(self):
        response = self.client.get(reverse("account_signup"))

        self.assertContains(response, "Account type")
        self.assertContains(response, "Buyer")
        self.assertContains(response, "Farmer")

    def test_signup_page_shows_optional_username_field(self):
        response = self.client.get(reverse("account_signup"))

        self.assertContains(response, "Username (optional)")
        self.assertContains(response, "Leave blank and we")

    def test_signup_uses_preferred_username(self):
        response = self.client.post(
            reverse("account_signup"),
            {
                "role": Profile.Role.BUYER,
                "username": "  Farm_Shop ",
                "email": "preferred@example.com",
                "display_name": "Test Farm",
                "password1": self.password,
                "password2": self.password,
            },
        )

        self.assertRedirects(
            response,
            reverse("account_email_verification_sent"),
            fetch_redirect_response=False,
        )
        user = User.objects.get(email="preferred@example.com")
        self.assertEqual(user.username, "farm_shop")

    def test_signup_rejects_invalid_username(self):
        response = self.client.post(
            reverse("account_signup"),
            {
                "role": Profile.Role.BUYER,
                "username": "not a username",
                "email": "invalid-handle@example.com",
                "display_name": "Test Farm",
                "password1": self.password,
                "password2": self.password,
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Start and end with a letter or number.")
        self.assertFalse(
            User.objects.filter(email="invalid-handle@example.com").exists()
        )

    def test_signup_rejects_duplicate_username_ignoring_case(self):
        User.objects.create_user(
            "farm_shop",
            email="existing@example.com",
            password=self.password,
        )

        response = self.client.post(
            reverse("account_signup"),
            {
                "role": Profile.Role.BUYER,
                "username": "FARM_SHOP",
                "email": "duplicate-handle@example.com",
                "display_name": "Test Farm",
                "password1": self.password,
                "password2": self.password,
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "That username is already taken.")
        self.assertFalse(
            User.objects.filter(email="duplicate-handle@example.com").exists()
        )

    def test_signup_rejects_reserved_username(self):
        response = self.client.post(
            reverse("account_signup"),
            {
                "role": Profile.Role.BUYER,
                "username": "Support",
                "email": "reserved-handle@example.com",
                "display_name": "Test Farm",
                "password1": self.password,
                "password2": self.password,
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "That username is reserved.")
        self.assertFalse(
            User.objects.filter(email="reserved-handle@example.com").exists()
        )

    def test_signup_survives_a_mail_outage(self):
        """A host that blocks SMTP must not turn signup into a 500.

        Render's free tier drops outbound SMTP, so the account was created and
        then the send raised, which allauth does not catch. The user now lands
        on the verification page with a warning instead of an error page.
        """

        with mock.patch(
            "allauth.account.adapter.DefaultAccountAdapter.send_mail",
            side_effect=TimeoutError("outbound SMTP is blocked"),
        ):
            response = self.client.post(
                reverse("account_signup"),
                {
                    "role": Profile.Role.BUYER,
                    "email": "mail-outage@example.com",
                    "display_name": "Test Farm",
                    "password1": self.password,
                    "password2": self.password,
                },
                follow=True,
            )

        self.assertEqual(response.status_code, 200)
        self.assertTrue(
            User.objects.filter(email="mail-outage@example.com").exists()
        )
        self.assertContains(response, "We could not send that email just now")

    def test_signup_creates_user_profile_and_verification_email(self):
        response = self.client.post(
            reverse("account_signup"),
            {
                "role": Profile.Role.BUYER,
                "email": "new@example.com",
                "display_name": "Test Farm",
                "password1": self.password,
                "password2": self.password,
            },
        )

        self.assertRedirects(
            response,
            reverse("account_email_verification_sent"),
            fetch_redirect_response=False,
        )

        user = User.objects.get(email="new@example.com")
        self.assertRegex(user.username, r"^user-[0-9a-f]{8}$")
        self.assertEqual(user.profile.role, Profile.Role.BUYER)
        self.assertFalse(user.emailaddress_set.get(email=user.email).verified)
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn("confirm", mail.outbox[0].body.lower())

    def test_signup_does_not_duplicate_an_existing_email(self):
        User.objects.create_user(
            "existing", email="taken@example.com", password=self.password
        )

        response = self.client.post(
            reverse("account_signup"),
            {
                "role": Profile.Role.BUYER,
                "email": "taken@example.com",
                "display_name": "Test Farm",
                "password1": self.password,
                "password2": self.password,
            },
        )

        # allauth hides whether the address is already registered, so it
        # redirects to the same confirmation page instead of creating a user.
        self.assertRedirects(
            response,
            reverse("account_email_verification_sent"),
            fetch_redirect_response=False,
        )
        self.assertEqual(User.objects.filter(email="taken@example.com").count(), 1)

    def test_signup_creates_farmer_account(self):
        response = self.client.post(
            reverse("account_signup"),
            {
                "role": Profile.Role.FARMER,
                "email": "farmer@example.com",
                "display_name": "Test Farm",
                "password1": self.password,
                "password2": self.password,
            },
        )

        self.assertRedirects(
            response,
            reverse("account_email_verification_sent"),
            fetch_redirect_response=False,
        )
        user = User.objects.get(email="farmer@example.com")
        self.assertEqual(user.profile.role, Profile.Role.FARMER)

    def test_signup_requires_an_account_type(self):
        response = self.client.post(
            reverse("account_signup"),
            {
                "email": "no-role@example.com",
                "display_name": "Test Farm",
                "password1": self.password,
                "password2": self.password,
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "This field is required.")
        self.assertFalse(User.objects.filter(email="no-role@example.com").exists())

    def test_signup_saves_the_display_name(self):
        response = self.client.post(
            reverse("account_signup"),
            {
                "role": Profile.Role.FARMER,
                "display_name": "  Maria's Farm  ",
                "email": "named@example.com",
                "password1": self.password,
                "password2": self.password,
            },
        )

        self.assertRedirects(
            response,
            reverse("account_email_verification_sent"),
            fetch_redirect_response=False,
        )
        user = User.objects.get(email="named@example.com")
        self.assertEqual(user.profile.display_name, "Maria's Farm")
        self.assertEqual(user.profile.public_name, "Maria's Farm")

    def test_signup_requires_a_display_name(self):
        response = self.client.post(
            reverse("account_signup"),
            {
                "role": Profile.Role.BUYER,
                "display_name": "  ",
                "email": "nameless@example.com",
                "password1": self.password,
                "password2": self.password,
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Display name")
        self.assertFalse(
            User.objects.filter(email="nameless@example.com").exists()
        )




@override_settings(
    SOCIALACCOUNT_PROVIDERS={
        "google": {"APP": {"client_id": "test", "secret": "test"}}
    }
)
class SocialSignupRoleTests(TestCase):
    def sociallogin(self):
        return SocialLogin(user=User(email="social@example.com"))

    def test_start_stores_role_and_redirects_to_provider(self):
        response = self.client.get(
            reverse(
                "social_signup_start",
                kwargs={"provider": "google", "role": Profile.Role.FARMER},
            )
        )

        self.assertRedirects(
            response,
            reverse("google_login"),
            fetch_redirect_response=False,
        )
        self.assertEqual(
            self.client.session[SOCIAL_SIGNUP_ROLE_SESSION_KEY],
            Profile.Role.FARMER,
        )

    def test_start_rejects_unknown_role_or_provider(self):
        cases = (
            {"provider": "google", "role": "admin"},
            {"provider": "not-a-provider", "role": Profile.Role.FARMER},
        )

        for kwargs in cases:
            with self.subTest(kwargs=kwargs):
                response = self.client.get(
                    reverse("social_signup_start", kwargs=kwargs)
                )
                self.assertEqual(response.status_code, 404)

    @override_settings(SOCIALACCOUNT_PROVIDERS={})
    def test_start_rejects_provider_without_credentials(self):
        response = self.client.get(
            reverse(
                "social_signup_start",
                kwargs={"provider": "google", "role": Profile.Role.BUYER},
            )
        )

        self.assertEqual(response.status_code, 404)

    def test_signup_page_links_google_to_role_start(self):
        response = self.client.get(reverse("account_signup"))

        self.assertContains(
            response,
            reverse(
                "social_signup_start",
                kwargs={"provider": "google", "role": Profile.Role.FARMER},
            ),
        )

    def test_social_signup_view_uses_custom_form(self):
        from allauth.socialaccount.views import SignupView

        self.assertIs(SignupView().get_form_class(), SocialSignupForm)

    def test_social_form_has_no_default_role(self):
        form = SocialSignupForm(sociallogin=self.sociallogin())

        self.assertTrue(form.fields["role"].required)
        self.assertIsNone(form.fields["role"].initial)

    def test_social_form_username_is_optional_and_scoped(self):
        form = SocialSignupForm(sociallogin=self.sociallogin())

        field = form.fields["username"]
        self.assertFalse(field.required)
        self.assertEqual(field.max_length, 30)
        self.assertIn("Leave blank", field.help_text)

    def test_social_form_clears_provider_username_prefill(self):
        sociallogin = SocialLogin(
            user=User(username="Social Person", email="social@example.com")
        )

        form = SocialSignupForm(sociallogin=sociallogin)

        self.assertEqual(form.initial["username"], "")

    def test_social_form_prefills_role_from_session(self):
        request = RequestFactory().get("/")
        request.session = {
            SOCIAL_SIGNUP_ROLE_SESSION_KEY: Profile.Role.FARMER,
        }

        with allauth_context.request_context(request):
            form = SocialSignupForm(sociallogin=self.sociallogin())

        self.assertEqual(form.fields["role"].initial, Profile.Role.FARMER)

    def test_social_form_saves_role_and_clears_session(self):
        user = User.objects.create_user(
            "social",
            email="social@example.com",
            password="temporary-pass-1",
        )
        request = RequestFactory().get("/")
        request.session = {
            SOCIAL_SIGNUP_ROLE_SESSION_KEY: Profile.Role.FARMER,
        }
        form = SocialSignupForm(sociallogin=self.sociallogin())
        form.cleaned_data = {"role": Profile.Role.FARMER}

        with mock.patch.object(
            AllauthSocialSignupForm,
            "save",
            return_value=user,
        ) as base_save:
            result = form.save(request)

        self.assertIs(result, user)
        self.assertEqual(user.profile.role, Profile.Role.FARMER)
        self.assertNotIn(SOCIAL_SIGNUP_ROLE_SESSION_KEY, request.session)
        base_save.assert_called_once_with(request)


class LoginFlowTests(TestCase):
    password = "temporary-pass-1"

    def setUp(self):
        self.user = User.objects.create_user(
            "buyer", email="buyer@example.com", password=self.password
        )

    def test_login_by_email_redirects_to_listings(self):
        EmailAddress.objects.create(
            user=self.user,
            email=self.user.email,
            verified=True,
            primary=True,
        )

        response = self.client.post(
            reverse("account_login"),
            {"login": self.user.email, "password": self.password},
        )

        self.assertRedirects(
            response,
            settings.LOGIN_REDIRECT_URL,
            fetch_redirect_response=False,
        )
        self.assertEqual(int(self.client.session["_auth_user_id"]), self.user.pk)

    def test_unverified_email_cannot_log_in(self):
        EmailAddress.objects.create(
            user=self.user,
            email=self.user.email,
            verified=False,
            primary=True,
        )

        response = self.client.post(
            reverse("account_login"),
            {"login": self.user.email, "password": self.password},
        )

        self.assertRedirects(
            response,
            reverse("account_email_verification_sent"),
            fetch_redirect_response=False,
        )
        self.assertNotIn("_auth_user_id", self.client.session)


@override_settings(
    STORAGES={
        "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
        "staticfiles": {
            "BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"
        },
    }
)
class AvatarTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            "buyer", email="buyer@example.com", password="temporary-pass-1"
        )
        self.media_root = tempfile.mkdtemp()
        self.media_override = override_settings(MEDIA_ROOT=self.media_root)
        self.media_override.enable()
        self.addCleanup(self.media_override.disable)
        self.addCleanup(shutil.rmtree, self.media_root, ignore_errors=True)

    def test_avatar_url_is_empty_without_upload_or_google(self):
        self.assertEqual(self.user.profile.avatar_url, "")

    @override_settings(
        SOCIALACCOUNT_PROVIDERS={
            "google": {"APP": {"client_id": "test", "secret": "test"}}
        }
    )
    def test_google_avatar_requires_opt_in(self):
        SocialAccount.objects.create(
            user=self.user,
            provider="google",
            uid="google-1",
            extra_data={"picture": "https://example.com/photo.jpg"},
        )

        self.assertEqual(self.user.profile.avatar_url, "")

        profile = self.user.profile
        profile.show_google_avatar = True
        profile.save(update_fields=["show_google_avatar"])
        profile.__dict__.pop("avatar_url", None)

        self.assertEqual(
            profile.avatar_url, "https://example.com/photo.jpg"
        )

    @override_settings(
        SOCIALACCOUNT_PROVIDERS={
            "google": {"APP": {"client_id": "test", "secret": "test"}}
        }
    )
    def test_uploaded_avatar_wins_over_google(self):
        SocialAccount.objects.create(
            user=self.user,
            provider="google",
            uid="google-1",
            extra_data={"picture": "https://example.com/photo.jpg"},
        )
        self.user.profile.avatar.save("me.png", ContentFile(image_bytes()))

        self.assertEqual(
            self.user.profile.avatar_url, self.user.profile.avatar.url
        )

    def test_profile_view_requires_login(self):
        response = self.client.get(reverse("profile"))

        self.assertRedirects(
            response,
            f"{reverse('account_login')}?next={reverse('profile')}",
        )

    def test_profile_view_uploads_avatar(self):
        self.client.force_login(self.user)

        response = self.client.post(
            reverse("profile"),
            {
                "avatar": SimpleUploadedFile(
                    "me.png", image_bytes(), content_type="image/png"
                )
            },
        )

        self.assertRedirects(response, reverse("profile"))
        self.user.profile.refresh_from_db()
        self.assertTrue(self.user.profile.avatar)
        self.assertTrue(Path(self.user.profile.avatar.path).exists())

    def test_edit_dialog_shows_no_current_file_text(self):
        """The photo controls must not print the stored filename or a Clear box."""

        self.user.profile.avatar.save("me.png", ContentFile(image_bytes()))
        self.client.force_login(self.user)

        response = self.client.get(
            reverse("profile"), {"tab": "settings", "edit": "1"}
        )

        body = response.content.decode()
        self.assertNotIn("Currently:", body)
        self.assertNotIn("id_avatar-clear", body)
        self.assertNotIn("id_cover-clear", body)

    def test_profile_view_uploads_a_cover_photo(self):
        self.client.force_login(self.user)

        response = self.client.post(
            reverse("profile"),
            {
                "cover": SimpleUploadedFile(
                    "cover.png", image_bytes(), content_type="image/png"
                )
            },
        )

        self.assertRedirects(response, reverse("profile"))
        self.user.profile.refresh_from_db()
        self.assertTrue(self.user.profile.cover)

        page = self.client.get(reverse("profile"))
        self.assertContains(page, self.user.profile.cover.url)

    def test_cover_photo_can_be_removed(self):
        profile = self.user.profile
        profile.cover.save("cover.png", ContentFile(image_bytes()))
        name = profile.cover.name
        storage = profile.cover.storage

        self.client.force_login(self.user)
        with self.captureOnCommitCallbacks(execute=True):
            response = self.client.post(
                reverse("profile"), {"remove_cover": "on"}
            )

        self.assertRedirects(response, reverse("profile"))
        profile.refresh_from_db()
        self.assertFalse(profile.cover)
        self.assertFalse(storage.exists(name))

    def test_profile_view_rejects_an_oversized_cover(self):
        self.client.force_login(self.user)
        oversized = SimpleUploadedFile(
            "huge.png",
            image_bytes() + b"0" * (5 * 1024 * 1024),
            content_type="image/png",
        )

        response = self.client.post(reverse("profile"), {"cover": oversized})

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Choose an image smaller than 5 MB.")
        self.user.profile.refresh_from_db()
        self.assertFalse(self.user.profile.cover)

    def test_replacing_avatar_refreshes_the_cached_url(self):
        profile = self.user.profile
        self.assertEqual(profile.avatar_url, "")

        form = ProfileForm(
            data={},
            files={
                "avatar": SimpleUploadedFile(
                    "new.png", image_bytes(), content_type="image/png"
                )
            },
            instance=profile,
        )

        self.assertTrue(form.is_valid())
        with self.captureOnCommitCallbacks(execute=True):
            profile = form.save()

        self.assertEqual(profile.avatar_url, profile.avatar.url)

    def test_replacing_avatar_deletes_the_old_file(self):
        profile = self.user.profile
        profile.avatar.save("old.png", ContentFile(image_bytes()))
        old_name = profile.avatar.name
        storage = profile.avatar.storage

        form = ProfileForm(
            data={},
            files={
                "avatar": SimpleUploadedFile(
                    "new.png", image_bytes(), content_type="image/png"
                )
            },
            instance=profile,
        )

        self.assertTrue(form.is_valid())
        with self.captureOnCommitCallbacks(execute=True):
            profile = form.save()

        self.assertNotEqual(profile.avatar.name, old_name)
        self.assertFalse(storage.exists(old_name))
        self.assertTrue(storage.exists(profile.avatar.name))

    def test_clearing_avatar_deletes_the_file(self):
        profile = self.user.profile
        profile.avatar.save("old.png", ContentFile(image_bytes()))
        old_name = profile.avatar.name
        storage = profile.avatar.storage

        form = ProfileForm(data={"remove_avatar": "on"}, instance=profile)

        self.assertTrue(form.is_valid())
        with self.captureOnCommitCallbacks(execute=True):
            profile = form.save()

        self.assertFalse(profile.avatar)
        self.assertFalse(storage.exists(old_name))

    @override_settings(
        SOCIALACCOUNT_PROVIDERS={
            "google": {"APP": {"client_id": "test", "secret": "test"}}
        }
    )
    def test_avatar_url_caches_the_social_account_lookup(self):
        SocialAccount.objects.create(
            user=self.user,
            provider="google",
            uid="google-1",
            extra_data={"picture": "https://example.com/photo.jpg"},
        )
        profile = self.user.profile
        profile.show_google_avatar = True
        profile.save(update_fields=["show_google_avatar"])

        with self.assertNumQueries(2):
            first = profile.avatar_url
        with self.assertNumQueries(0):
            second = profile.avatar_url

        self.assertEqual(first, "https://example.com/photo.jpg")
        self.assertEqual(second, first)

    def test_deleting_profile_removes_the_avatar_file(self):
        profile = self.user.profile
        profile.avatar.save("old.png", ContentFile(image_bytes()))
        name = profile.avatar.name
        storage = profile.avatar.storage

        with self.captureOnCommitCallbacks(execute=True):
            profile.delete()

        self.assertFalse(storage.exists(name))

    def test_deleting_user_removes_the_avatar_file(self):
        profile = self.user.profile
        profile.avatar.save("old.png", ContentFile(image_bytes()))
        name = profile.avatar.name
        storage = profile.avatar.storage

        with self.captureOnCommitCallbacks(execute=True):
            self.user.delete()

        self.assertFalse(storage.exists(name))

    def test_profile_view_rejects_oversized_avatar_before_decoding(self):
        self.client.force_login(self.user)
        oversized = SimpleUploadedFile(
            "huge.png",
            image_bytes() + b"0" * (5 * 1024 * 1024),
            content_type="image/png",
        )

        with mock.patch(
            "accounts.forms.scrub_image",
            side_effect=AssertionError("Pillow should not open an oversized file"),
        ):
            response = self.client.post(
                reverse("profile"), {"avatar": oversized}
            )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Choose an image smaller than 5 MB.")

    def test_profile_view_summarises_a_submitted_error_and_strokes_the_field(self):
        """A rejected avatar is visible at the top and on the field itself."""

        self.client.force_login(self.user)
        oversized = SimpleUploadedFile(
            "huge.png",
            image_bytes() + b"0" * (5 * 1024 * 1024),
            content_type="image/png",
        )

        response = self.client.post(reverse("profile"), {"avatar": oversized})

        self.assertEqual(response.status_code, 200)
        body = response.content.decode()
        self.assertIn("Choose an image smaller than 5 MB.", body)
        self.assertIn("Please fix the highlighted fields.", body)
        self.assertIn('href="#id_avatar"', body)
        self.assertIn('<div class="field-error">', body)
        # The summary comes before the form it describes.
        self.assertLess(
            body.index("Please fix the highlighted fields."),
            body.index('id="id_avatar"'),
        )

    def test_profile_view_summarises_a_form_wide_error(self):
        """Form-wide errors reach the summary; the request and page are real.

        ProfileForm has no form-wide validation of its own, so a subclass
        supplies the submitted error while the view and template stay real.
        """

        class FormWideErrorForm(ProfileForm):
            def clean(self):
                cleaned = super().clean()
                self.add_error(None, "This profile change was refused.")
                return cleaned

        self.client.force_login(self.user)

        with mock.patch("accounts.views.ProfileForm", FormWideErrorForm):
            response = self.client.post(reverse("profile"), {})

        self.assertEqual(response.status_code, 200)
        body = response.content.decode()
        self.assertIn("Please fix the highlighted fields.", body)
        self.assertIn("<li>This profile change was refused.</li>", body)
        self.assertLess(
            body.index("This profile change was refused."),
            body.index('id="id_display_name"'),
        )

    def test_profile_view_rejects_non_image(self):
        self.client.force_login(self.user)

        response = self.client.post(
            reverse("profile"),
            {
                "avatar": SimpleUploadedFile(
                    "notes.txt", b"not an image", content_type="text/plain"
                )
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Upload a valid image")
        self.user.profile.refresh_from_db()
        self.assertFalse(self.user.profile.avatar)

    def test_avatar_upload_strips_exif_metadata(self):
        image = Image.new("RGB", (20, 20), "blue")
        exif = image.getexif()
        exif[0x010E] = "Secret GPS location"
        buffer = io.BytesIO()
        image.save(buffer, format="JPEG", exif=exif.tobytes())

        profile = self.user.profile
        form = ProfileForm(
            data={},
            files={
                "avatar": SimpleUploadedFile(
                    "avatar.jpg", buffer.getvalue(), content_type="image/jpeg"
                )
            },
            instance=profile,
        )

        self.assertTrue(form.is_valid())
        with self.captureOnCommitCallbacks(execute=True):
            profile = form.save()

        with Image.open(profile.avatar.path) as saved:
            self.assertEqual(len(saved.getexif()), 0)

    def test_avatar_partial_uses_the_public_name(self):
        from django.template.loader import render_to_string

        self.user.first_name = "Maria"
        self.user.last_name = "Santos"
        self.user.save(update_fields=["first_name", "last_name"])

        other = User.objects.create_user(
            username="viewer-handle",
            email="viewer@example.com",
            password="temporary-pass-1",
        )
        request = RequestFactory().get("/")
        request.user = other

        html = render_to_string(
            "partials/avatar.html",
            {"avatar_user": self.user},
            request=request,
        )

        self.assertIn(self.user.profile.public_name, html)
        self.assertNotIn(self.user.username, html)
        self.assertNotIn("Maria", html)
        self.assertNotIn("Santos", html)
        self.assertNotIn(self.user.email, html)

        own_request = RequestFactory().get("/")
        own_request.user = self.user
        own_html = render_to_string(
            "partials/avatar.html",
            {"avatar_user": self.user},
            request=own_request,
        )
        self.assertIn("Maria Santos", own_html)
        self.assertNotIn(self.user.email, own_html)

    def test_profile_updates_display_name(self):
        self.client.force_login(self.user)

        response = self.client.post(
            reverse("profile"),
            {"display_name": "  Santos Family Farm  "},
        )

        self.assertRedirects(response, reverse("profile"))
        self.user.profile.refresh_from_db()
        self.assertEqual(self.user.profile.display_name, "Santos Family Farm")
        self.assertEqual(
            self.user.profile.public_name, "Santos Family Farm"
        )

    def test_settings_tab_keeps_the_edit_dialog_closed(self):
        """Opening the Security tab must not pop the profile modal."""

        self.client.force_login(self.user)

        response = self.client.get(reverse("profile"), {"tab": "settings"})

        body = response.content.decode()
        self.assertEqual(body.count('id="id_display_name"'), 1)
        self.assertNotIn("profile-dialog--static", body)
        self.assertNotRegex(body, r"<dialog[^>]*\sopen\b")

    def test_edit_link_renders_the_edit_dialog_open(self):
        """`&edit=1` is the no-JavaScript path to the one profile form."""

        self.client.force_login(self.user)

        response = self.client.get(
            reverse("profile"), {"tab": "settings", "edit": "1"}
        )

        body = response.content.decode()
        self.assertIn("profile-dialog--static", body)
        self.assertRegex(body, r"<dialog[^>]*\sopen\b")
        self.assertEqual(body.count('id="id_display_name"'), 1)
        # One form, and it lives inside the dialog rather than beside it.
        self.assertLess(
            body.index('id="edit-profile"'), body.index('id="id_display_name"')
        )

    def test_failed_save_reopens_the_edit_dialog(self):
        self.client.force_login(self.user)

        response = self.client.post(
            reverse("profile"),
            {
                "avatar": SimpleUploadedFile(
                    "notes.txt", b"not an image", content_type="text/plain"
                )
            },
        )

        body = response.content.decode()
        self.assertEqual(response.status_code, 200)
        self.assertRegex(body, r"<dialog[^>]*\sopen\b")

    def test_security_tab_shows_the_account_facts(self):
        self.client.force_login(self.user)

        response = self.client.get(reverse("profile"), {"tab": "settings"})

        body = response.content.decode()
        self.assertIn("Security", body)
        self.assertIn(self.user.email, body)
        self.assertIn(f"@{self.user.username}", body)
        self.assertIn("Two-factor authentication", body)
        self.assertIn('href="' + reverse("account_change_password") + '"', body)
        self.assertIn(reverse("account_email"), body)

    @override_settings(
        SOCIALACCOUNT_PROVIDERS={
            "google": {"APP": {"client_id": "test", "secret": "test"}}
        }
    )
    def test_security_tab_offers_google_connect_for_email_accounts(self):
        self.client.force_login(self.user)

        response = self.client.get(reverse("profile"), {"tab": "settings"})

        body = response.content.decode()
        self.assertIn("Connect Google", body)
        self.assertIn("process=connect", body)

    @override_settings(SOCIALACCOUNT_PROVIDERS={})
    def test_security_tab_hides_google_without_credentials(self):
        self.client.force_login(self.user)

        response = self.client.get(reverse("profile"), {"tab": "settings"})

        self.assertNotContains(response, "Connect Google")


class RoleUpgradeTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            "upgrade-buyer",
            email="upgrade-buyer@example.com",
            password="temporary-pass-1",
        )

    def test_become_farmer_requires_login(self):
        response = self.client.post(reverse("become_farmer"))

        self.assertRedirects(
            response,
            f"{reverse('account_login')}?next={reverse('become_farmer')}",
        )

    def test_become_farmer_is_post_only(self):
        self.client.force_login(self.user)

        self.assertEqual(
            self.client.get(reverse("become_farmer")).status_code, 405
        )

    def test_buyer_can_upgrade_and_keeps_the_account(self):
        self.client.force_login(self.user)

        response = self.client.post(reverse("become_farmer"), follow=True)

        self.user.profile.refresh_from_db()
        self.assertEqual(self.user.profile.role, Profile.Role.FARMER)
        self.assertContains(response, "Sell produce")

    def test_buyer_sees_the_upgrade_link(self):
        self.client.force_login(self.user)

        response = self.client.get(reverse("listings"))

        self.assertContains(response, "Start selling")
        self.assertNotContains(response, "Sell produce")


class SocialEmailMatchTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            "social-local",
            email="social-local@example.com",
            password="temporary-pass-1",
        )
        self.address = EmailAddress.objects.create(
            user=self.user,
            email=self.user.email,
            verified=False,
            primary=True,
        )
        self.sociallogin = SimpleNamespace(
            email_addresses=[
                SimpleNamespace(email=self.user.email, verified=True)
            ],
            provider=SimpleNamespace(
                app=None,
                get_settings=lambda: {"EMAIL_AUTHENTICATION": True},
            ),
        )
        self.adapter = SocialAccountAdapter()

    def test_unverified_local_address_is_not_used(self):
        self.assertIsNone(
            self.adapter.authenticate_by_email(self.sociallogin)
        )

    def test_verified_local_address_is_used(self):
        self.address.verified = True
        self.address.save(update_fields=["verified"])

        result = self.adapter.authenticate_by_email(self.sociallogin)

        self.assertIsNotNone(result)
        self.assertEqual(result[0], self.user)


class BaseNavigationTests(TestCase):
    password = "temporary-pass-1"

    def setUp(self):
        self.buyer = User.objects.create_user(
            "nav-buyer",
            email="nav-buyer@example.com",
            password=self.password,
        )
        self.farmer = User.objects.create_user(
            "nav-farmer",
            email="nav-farmer@example.com",
            password=self.password,
        )
        self.farmer.profile.role = Profile.Role.FARMER
        self.farmer.profile.save(update_fields=["role"])

    def test_anonymous_navigation_offers_login_and_signup(self):
        response = self.client.get(reverse("account_login"))

        self.assertContains(response, "Log in")
        self.assertContains(response, "Sign up")
        self.assertNotContains(response, "Sell produce")
        self.assertNotContains(response, "Log out")

    def test_buyer_navigation_hides_farmer_links(self):
        self.client.force_login(self.buyer)

        response = self.client.get(reverse("profile"))

        self.assertContains(response, "Log out")
        self.assertContains(response, "Saved")
        self.assertContains(response, "Start selling")
        self.assertNotContains(response, "Sell produce")
        self.assertNotContains(response, "My listings")
        nav = response.content.decode().split("<nav", 1)[1].split("</nav>", 1)[0]
        self.assertNotIn("Become a farmer", nav)

    def test_the_avatar_opens_the_account_menu(self):
        self.client.force_login(self.buyer)

        response = self.client.get(reverse("listings"))

        self.assertContains(response, 'id="profile-menu"')
        self.assertContains(response, "data-profile-menu-open")
        for label in (
            "Profile",
            "Start selling",
            "Account settings",
            "Log out",
        ):
            self.assertContains(response, label)
        # The upgrade is one way, so the menu says so before the click.
        self.assertContains(
            response,
            "This switches your account to a farmer account. It cannot be undone.",
        )

    def test_anonymous_visitors_have_no_account_sheet(self):
        response = self.client.get(reverse("listings"))

        self.assertNotContains(response, 'id="profile-menu"')

    def test_farmer_navigation_shows_selling_links(self):
        self.client.force_login(self.farmer)

        response = self.client.get(reverse("profile"))

        self.assertContains(response, "Sell produce")
        self.assertNotContains(response, "My listings")
        self.assertContains(response, "Log out")


class LanguageSwitchPlacementTests(TestCase):
    """The switch belongs at the footer, not in the header nav."""

    def test_marketplace_shell_puts_the_switch_in_the_footer(self):
        response = self.client.get(reverse("listings"))

        html = response.content.decode()
        nav = html.split("<nav", 1)[1].split("</nav>", 1)[0]
        footer = html.split("<footer", 1)[1].split("</footer>", 1)[0]

        self.assertEqual(html.count(reverse("set_language")), 1)
        self.assertNotIn(reverse("set_language"), nav)
        self.assertIn(reverse("set_language"), footer)

    def test_auth_shell_renders_a_single_switch(self):
        response = self.client.get(reverse("account_login"))

        html = response.content.decode()

        self.assertEqual(html.count(reverse("set_language")), 1)

    def test_auth_shell_puts_the_switch_in_the_page_footer(self):
        response = self.client.get(reverse("account_login"))

        html = response.content.decode()
        before_footer = html.split('class="auth-page-footer"', 1)[0]
        footer = html.split('class="auth-page-footer"', 1)[1].split(
            "</footer>", 1
        )[0]

        self.assertNotIn(reverse("set_language"), before_footer)
        self.assertIn(reverse("set_language"), footer)

    def test_footer_links_the_privacy_and_security_notices(self):
        response = self.client.get(reverse("listings"))

        html = response.content.decode()
        footer = html.split("<footer", 1)[1].split("</footer>", 1)[0]

        self.assertIn(">Privacy<", footer)
        self.assertIn(">Security<", footer)
        self.assertIn(
            'href="{}#security"'.format(reverse("privacy_notice")), footer
        )

    def test_the_switch_names_the_other_language_in_its_own_word(self):
        self.client.cookies[settings.LANGUAGE_COOKIE_NAME] = "fil"

        response = self.client.get(reverse("listings"))
        html = response.content.decode()
        footer = html.split("<footer", 1)[1].split("</footer>", 1)[0]

        # "English" is the language's own name, not a word to translate into
        # the language the page happens to be in.
        self.assertIn("English", footer)
        self.assertNotIn("Ingles", footer)

    def test_language_switch_is_a_green_pill(self):
        response = self.client.get(reverse("listings"))

        html = response.content.decode()
        footer = html.split("<footer", 1)[1].split("</footer>", 1)[0]

        self.assertIn("bg-leaf", footer)
        self.assertIn("text-white", footer)


class TwoFactorTests(TestCase):
    password = "temporary-pass-1"

    def setUp(self):
        self.buyer = User.objects.create_user(
            "mfa-buyer",
            email="mfa-buyer@example.com",
            password=self.password,
        )
        self.staff = User.objects.create_user(
            "mfa-staff",
            email="mfa-staff@example.com",
            password=self.password,
            is_staff=True,
        )

    def test_profile_offers_enrollment_to_every_user(self):
        self.client.force_login(self.buyer)

        response = self.client.get(reverse("profile"))

        self.assertContains(response, "Set up two-factor authentication")
        self.assertNotContains(response, "Staff accounts must set this up.")

    def test_profile_tells_staff_that_enrollment_is_mandatory(self):
        self.client.force_login(self.staff)

        # The middleware normally sends an unenrolled staff member straight to
        # the activation page, so this branch only renders with the break-glass
        # setting on; keep the copy honest for that case.
        with override_settings(STAFF_MFA_REQUIRED=False):
            response = self.client.get(reverse("profile"))

        self.assertContains(response, "Staff accounts must set this up.")

    def test_profile_links_to_management_once_enrolled(self):
        enable_totp(self.buyer)
        self.client.force_login(self.buyer)

        response = self.client.get(reverse("profile"))

        self.assertContains(response, "Manage two-factor authentication")
        self.assertNotContains(response, "Set up two-factor authentication")

    def test_activation_page_renders_the_qr_code(self):
        self.client.force_login(self.staff)

        with override_settings(MFA_REAUTHENTICATION_REQUIRED=False):
            response = self.client.get(reverse("mfa_activate_totp"))

        self.assertEqual(response.status_code, 200)
        # The QR is an inline SVG data URI, which the image CSP allows.
        self.assertContains(response, "data:image/svg+xml;base64,")

    def test_enrolled_user_sees_the_authenticator_listed(self):
        enable_totp(self.buyer)
        self.client.force_login(self.buyer)

        response = self.client.get(reverse("mfa_index"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(
            response,
            "Authentication using an authenticator app is active.",
        )

    def test_staff_without_authenticator_is_sent_to_enrollment(self):
        self.client.force_login(self.staff)

        response = self.client.get(reverse("listings"))

        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, reverse("mfa_activate_totp"))

    def test_staff_enrollment_does_not_loop(self):
        self.client.force_login(self.staff)

        response = self.client.get(reverse("listings"), follow=True)

        self.assertEqual(response.status_code, 200)
        self.assertLessEqual(len(response.redirect_chain), 2)

    def test_enrolled_staff_browse_normally(self):
        enable_totp(self.staff)
        self.client.force_login(self.staff)

        response = self.client.get(reverse("listings"))

        self.assertEqual(response.status_code, 200)

    def test_buyer_needs_no_second_factor(self):
        self.client.force_login(self.buyer)

        response = self.client.get(reverse("listings"))

        self.assertEqual(response.status_code, 200)

    def test_break_glass_setting_lets_staff_through(self):
        self.client.force_login(self.staff)

        with override_settings(STAFF_MFA_REQUIRED=False):
            response = self.client.get(reverse("listings"))

        self.assertEqual(response.status_code, 200)


class AuthShellMessageTests(TestCase):
    """Queued messages must show in the signed-out shell, not disappear."""

    def render_shell(self, level, text):
        request = RequestFactory().get(reverse("account_login"))
        request.user = AnonymousUser()
        setattr(request, "_messages", CookieStorage(request))
        add_message(request, level, text)
        return render_to_string("account/base_auth.html", request=request)

    def test_auth_shell_renders_queued_messages_at_their_level(self):
        html = self.render_shell(message_constants.ERROR, "Something went wrong.")

        stacks, items = flash_stack_state(html)
        self.assertEqual(stacks, 1)
        self.assertEqual(
            items,
            [{"level": "error", "role": "alert", "inside_stack": True}],
        )
        self.assertIn("Something went wrong.", html)
        self.assertIn('class="flash flash--error"', html)
        self.assertIn("data-flash-dismiss", html)
        self.assertIn('aria-label="Dismiss"', html)
        # Icons come from the one sprite the script also references.
        self.assertIn('id="flash-icon-error"', html)
        self.assertIn('id="flash-icon-close"', html)
        self.assertNotIn("data-flash-prototype", html)

    def test_success_messages_use_the_polite_status_role(self):
        html = self.render_shell(
            message_constants.SUCCESS, "Your profile was updated."
        )

        stacks, items = flash_stack_state(html)
        self.assertEqual(stacks, 1)
        self.assertEqual(
            items,
            [{"level": "success", "role": "status", "inside_stack": True}],
        )
        self.assertIn('class="flash flash--success"', html)

    def test_rebuilt_assets_are_requested_at_a_new_url(self):
        """The stylesheet and script carry the file's mtime.

        Without it a browser keeps the old stylesheet, and the inline
        message card it styles wins over the fixed stack rules.
        """

        request = RequestFactory().get(reverse("account_login"))
        request.user = AnonymousUser()

        for template in ("account/base_auth.html", "base.html"):
            html = render_to_string(template, request=request)
            self.assertRegex(html, r"css_output/output\.css\?v=\d+")
            self.assertRegex(html, r"js/flash\.js\?v=\d+")

    def test_all_levels_render_without_javascript(self):
        """Every queued message is server-rendered; the script only enhances."""

        request = RequestFactory().get(reverse("account_login"))
        request.user = AnonymousUser()
        setattr(request, "_messages", CookieStorage(request))
        add_message(request, message_constants.SUCCESS, "Saved change.")
        add_message(request, message_constants.ERROR, "Refused change.")
        add_message(request, message_constants.WARNING, "Careful choice.")

        html = render_to_string("account/base_auth.html", request=request)

        stacks, items = flash_stack_state(html)
        self.assertEqual(stacks, 1)
        self.assertEqual(
            items,
            [
                {"level": "success", "role": "status", "inside_stack": True},
                {"level": "error", "role": "alert", "inside_stack": True},
                {"level": "warning", "role": "alert", "inside_stack": True},
            ],
        )
        self.assertIn('class="flash flash--success"', html)
        self.assertIn('class="flash flash--error"', html)
        self.assertIn('class="flash flash--warning"', html)
        self.assertEqual(html.count('role="alert"'), 2)
        self.assertEqual(html.count('role="status"'), 1)
        # Every item names its level for assistive technology.
        self.assertIn("Success: </span>Saved change.", html)
        self.assertIn("Error: </span>Refused change.", html)
        self.assertIn("Warning: </span>Careful choice.", html)
        # Three icons plus three hidden dismiss buttons, all server-rendered.
        self.assertEqual(html.count('<span class="flash-icon" aria-hidden="true">'), 3)
        self.assertEqual(html.count('aria-label="Dismiss"'), 3)
        self.assertNotIn("data-flash-prototype", html)
        # Nothing above depends on the script: the `js` class only exists once
        # flash.js runs, and it is the only thing that reveals the buttons.
        self.assertNotIn('class="js"', html)


class SecurityDialogTests(TestCase):
    """The Settings rows open dialogs; the full pages stay as the no-JS path."""

    password = "temporary-pass-1"

    def setUp(self):
        self.user = User.objects.create_user(
            "buyer", email="buyer@example.com", password=self.password
        )
        EmailAddress.objects.create(
            user=self.user, email=self.user.email, verified=True, primary=True
        )
        self.client.force_login(self.user)

    def htmx(self):
        return {"HX-Request": "true"}

    def test_settings_tab_holds_the_three_security_dialogs(self):
        response = self.client.get(reverse("profile"), {"tab": "settings"})

        self.assertContains(response, 'id="security-email"')
        self.assertContains(response, 'id="security-username"')
        self.assertContains(response, 'id="security-password"')
        self.assertContains(response, 'data-security-dialog="security-email"')
        self.assertContains(response, "js/security-dialogs.js")

    def test_email_dialog_renders_the_fragment_only(self):
        response = self.client.get(reverse("security_email"), headers=self.htmx())

        self.assertEqual(response.status_code, 200)
        body = response.content.decode()
        self.assertIn("buyer@example.com", body)
        self.assertIn("This is the address you sign in with.", body)
        self.assertNotIn("<html", body)

    def test_only_one_email_address_is_allowed(self):
        response = self.client.get(reverse("security_email"), headers=self.htmx())

        self.assertNotContains(response, 'name="action_add"')
        self.assertNotContains(response, 'name="action_remove"')
        self.assertContains(response, "Change email")

    def test_email_dialog_without_htmx_goes_to_the_full_page(self):
        response = self.client.get(reverse("security_email"))

        self.assertRedirects(
            response, reverse("account_email"), fetch_redirect_response=False
        )

    def test_a_second_address_is_refused(self):
        response = self.client.post(
            reverse("security_email"),
            {"action_add": "", "email": "second@example.com"},
            headers=self.htmx(),
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "field-error")
        self.assertEqual(EmailAddress.objects.filter(user=self.user).count(), 1)

    def test_password_dialog_shows_the_change_form(self):
        response = self.client.get(reverse("security_password"), headers=self.htmx())

        self.assertContains(response, 'name="oldpassword"')
        self.assertContains(response, "Change password")

    def test_password_dialog_sets_a_password_for_a_google_only_account(self):
        self.user.set_unusable_password()
        self.user.save(update_fields=["password"])
        # Clearing the password rotates the session hash, which signs the
        # client out; sign back in as the Google-only account.
        self.client.force_login(self.user)

        response = self.client.get(reverse("security_password"), headers=self.htmx())

        self.assertEqual(
            response.status_code, 200, response.headers.get("Location")
        )
        self.assertContains(response, "Set a password")
        self.assertContains(response, 'name="password1"')
        self.assertNotContains(response, 'name="oldpassword"')

    def test_changing_the_password_answers_with_a_flash_and_closes(self):
        response = self.client.post(
            reverse("security_password"),
            {
                "oldpassword": self.password,
                "password1": "brand-new-pass-2",
                "password2": "brand-new-pass-2",
            },
            headers=self.htmx(),
        )

        self.assertEqual(response.status_code, 204)
        self.assertEqual(response.headers["HX-Trigger"], "security-done")
        self.assertEqual(response.headers["X-Flash-Level"], "success")
        self.assertIn("Password", response.headers["X-Flash-Message"])
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password("brand-new-pass-2"))

    def test_username_dialog_renders_the_fragment_only(self):
        response = self.client.get(reverse("username_change"), headers=self.htmx())

        self.assertContains(response, 'name="username"')
        self.assertNotContains(response, "<html")

    def test_changing_the_username_answers_with_a_flash_and_closes(self):
        response = self.client.post(
            reverse("username_change"),
            {"username": "fresh_handle"},
            headers=self.htmx(),
        )

        self.assertEqual(response.status_code, 204)
        self.assertEqual(response.headers["HX-Trigger"], "security-done")
        self.assertIn("username was updated", response.headers["X-Flash-Message"])
        self.user.refresh_from_db()
        self.assertEqual(self.user.username, "fresh_handle")

    def test_an_invalid_username_re_renders_the_dialog_with_the_error(self):
        response = self.client.post(
            reverse("username_change"), {"username": "x"}, headers=self.htmx()
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "field-error")
        self.assertNotContains(response, "<html")

    def test_every_dialog_form_posts_through_htmx_with_a_csrf_token(self):
        SocialAccount.objects.create(
            user=self.user, provider="google", uid="google-1", extra_data={}
        )

        for name, target in (
            ("security_password", "#security-password"),
            ("username_change", "#security-username"),
            ("security_google", "#security-google"),
        ):
            with self.subTest(name=name):
                response = self.client.get(reverse(name), headers=self.htmx())
                self.assertContains(response, "csrfmiddlewaretoken")
                self.assertContains(response, f'hx-target="{target}"')

        # One verified address leaves nothing to submit in the email dialog.
        email = self.client.get(reverse("security_email"), headers=self.htmx())
        self.assertNotContains(email, "<form")

    @override_settings(
        SOCIALACCOUNT_PROVIDERS={
            "google": {"APP": {"client_id": "test", "secret": "test"}}
        }
    )
    def test_the_google_mark_names_the_google_account(self):
        SocialAccount.objects.create(
            user=self.user, provider="google", uid="google-1", extra_data={}
        )

        settings_tab = self.client.get(reverse("profile"), {"tab": "settings"})
        dialog = self.client.get(reverse("security_google"), headers=self.htmx())

        self.assertContains(settings_tab, "Google account")
        self.assertContains(settings_tab, "#4285F4")
        self.assertContains(dialog, "#4285F4")

    def test_google_dialog_lists_the_connected_account(self):
        SocialAccount.objects.create(
            user=self.user, provider="google", uid="google-1", extra_data={}
        )

        response = self.client.get(reverse("security_google"), headers=self.htmx())

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Connected accounts")
        self.assertContains(response, 'name="account"')
        self.assertNotContains(response, "<html")

    @override_settings(
        SOCIALACCOUNT_PROVIDERS={
            "google": {"APP": {"client_id": "test", "secret": "test"}}
        }
    )
    def test_removing_the_google_account_disconnects_it(self):
        # allauth's DisconnectForm resolves the provider app before removing
        # the row, so the test supplies the credentials CI does not have.
        account = SocialAccount.objects.create(
            user=self.user, provider="google", uid="google-1", extra_data={}
        )

        response = self.client.post(
            reverse("security_google"), {"account": account.pk}, headers=self.htmx()
        )

        self.assertEqual(response.status_code, 204)
        self.assertEqual(response.headers["HX-Trigger"], "security-done")
        self.assertFalse(SocialAccount.objects.filter(pk=account.pk).exists())

    @override_settings(
        SOCIALACCOUNT_PROVIDERS={
            "google": {"APP": {"client_id": "test", "secret": "test"}}
        }
    )
    def test_the_security_card_opens_google_management_in_the_dialog(self):
        SocialAccount.objects.create(
            user=self.user, provider="google", uid="google-1", extra_data={}
        )

        response = self.client.get(reverse("profile"), {"tab": "settings"})

        self.assertContains(response, 'id="security-google"')
        self.assertContains(response, 'data-security-dialog="security-google"')

    def test_security_card_fragment_carries_the_current_facts(self):
        response = self.client.get(reverse("security_card"))

        self.assertContains(response, "@buyer")
        self.assertContains(response, "buyer@example.com")
        self.assertNotContains(response, "<html")

    def test_the_full_pages_still_serve_without_javascript(self):
        for name in ("account_email", "account_change_password", "username_change"):
            with self.subTest(name=name):
                self.assertEqual(self.client.get(reverse(name)).status_code, 200)

    def test_a_reauthentication_redirect_is_followed_not_swapped(self):
        from .views import _redirect_to_reauthentication

        response = _redirect_to_reauthentication(
            HttpResponseRedirect("/accounts/reauthenticate/?next=/accounts/")
        )

        self.assertEqual(response.status_code, 204)
        self.assertEqual(
            response["HX-Redirect"], "/accounts/reauthenticate/?next=/accounts/"
        )

    def test_an_ordinary_redirect_is_left_alone(self):
        from .views import _redirect_to_reauthentication

        response = HttpResponseRedirect("/accounts/email/")

        self.assertIs(_redirect_to_reauthentication(response), response)


class EmailChangeTests(TestCase):
    """Code for the address on file, then a link for the new one."""

    password = "temporary-pass-1"

    def setUp(self):
        cache.clear()
        mail.outbox.clear()
        self.user = User.objects.create_user(
            "buyer", email="buyer@example.com", password=self.password
        )
        EmailAddress.objects.create(
            user=self.user, email=self.user.email, verified=True, primary=True
        )
        self.client.force_login(self.user)

    def htmx(self):
        return {"HX-Request": "true"}

    def post_change(self, **data):
        return self.client.post(
            reverse("security_email_change"), data, headers=self.htmx()
        )

    def code_sent(self):
        return re.search(r"\b(\d{6})\b", mail.outbox[-1].body).group(1)

    def reach_the_new_address_step(self):
        self.post_change(step="send-code")
        self.post_change(step="verify-code", code=self.code_sent())

    def request_new_address(self, email="new@example.com"):
        self.reach_the_new_address_step()
        return self.post_change(step="request-new", email=email)

    def link_from_email(self):
        body = mail.outbox[-1].body
        return re.search(r"https?://\S+", body).group(0)

    def test_the_change_steps_carry_a_csrf_token(self):
        warning = self.client.get(
            reverse("security_email_change"), {"step": "warn"}, headers=self.htmx()
        )
        self.assertContains(warning, "csrfmiddlewaretoken")

        self.post_change(step="send-code")
        wrong = "111111" if self.code_sent() != "111111" else "222222"
        code_step = self.post_change(step="verify-code", code=wrong)
        self.assertContains(code_step, "csrfmiddlewaretoken")

    def test_the_warning_names_the_address_it_replaces(self):
        response = self.client.get(
            reverse("security_email_change"), {"step": "warn"}, headers=self.htmx()
        )

        self.assertContains(response, "Changing your email address will replace it.")
        self.assertContains(response, "buyer@example.com")

    def test_requesting_a_code_emails_the_current_address(self):
        response = self.post_change(step="send-code")

        self.assertContains(response, "6-digit code")
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, ["buyer@example.com"])
        self.assertRegex(mail.outbox[0].body, r"\b\d{6}\b")
        # The address in the notice is masked, not printed in full.
        self.assertContains(response, "b***r@example.com")
        self.assertNotContains(response, "buyer@example.com")

    def test_the_code_step_shows_the_resend_countdown(self):
        response = self.post_change(step="send-code")

        self.assertContains(response, 'data-resend-countdown="60"')
        self.assertContains(response, "Send a new code in 60s")

    def test_a_resend_within_a_minute_is_refused(self):
        self.post_change(step="send-code")

        response = self.post_change(step="send-code")

        self.assertContains(response, "Wait")
        self.assertEqual(len(mail.outbox), 1)

    def test_the_sent_step_masks_the_new_address(self):
        response = self.request_new_address("new@example.com")

        self.assertContains(response, "n*w@example.com")
        self.assertNotContains(response, "new@example.com")

    def test_a_wrong_code_stays_on_the_code_step(self):
        self.post_change(step="send-code")
        wrong = "111111" if self.code_sent() != "111111" else "222222"

        response = self.post_change(step="verify-code", code=wrong)

        self.assertContains(response, "That code is not right.")
        self.assertNotContains(response, "New email address")

    def test_the_code_step_refuses_without_a_requested_code(self):
        response = self.post_change(step="verify-code", code="123456")

        self.assertContains(response, "That code expired.")
        self.assertNotContains(response, "New email address")

    def test_the_right_code_opens_the_new_address_step(self):
        self.reach_the_new_address_step()

        response = self.client.get(
            reverse("security_email_change"), headers=self.htmx()
        )

        self.assertContains(response, "New email address")
        self.assertContains(response, 'name="email"')

    def test_the_new_address_step_needs_the_code_first(self):
        response = self.post_change(step="request-new", email="new@example.com")

        self.assertContains(response, "Confirm the code we sent")
        self.assertEqual(len(mail.outbox), 0)

    def test_a_taken_address_is_refused(self):
        User.objects.create_user(
            "other", email="taken@example.com", password=self.password
        )

        response = self.request_new_address("taken@example.com")

        self.assertContains(response, "already in use")
        # Only the code was sent; no confirmation link went out.
        self.assertEqual(len(mail.outbox), 1)

    def test_the_link_swaps_the_single_address_and_tells_the_old_one(self):
        self.request_new_address()
        link = self.link_from_email()

        self.client.logout()
        response = self.client.get(urlparse(link).path)

        self.assertRedirects(
            response,
            reverse("profile") + "?tab=settings",
            fetch_redirect_response=False,
        )
        self.user.refresh_from_db()
        self.assertEqual(self.user.email, "new@example.com")
        address = EmailAddress.objects.get(user=self.user)
        self.assertEqual(address.email, "new@example.com")
        self.assertTrue(address.verified)
        self.assertTrue(address.primary)
        self.assertEqual(EmailAddress.objects.filter(user=self.user).count(), 1)
        self.assertEqual(mail.outbox[-1].to, ["buyer@example.com"])
        self.assertIn("changed to new@example.com", mail.outbox[-1].body)

    def test_a_replayed_link_changes_nothing(self):
        self.request_new_address()
        path = urlparse(self.link_from_email()).path
        self.client.get(path)

        self.client.get(path)

        self.user.refresh_from_db()
        self.assertEqual(self.user.email, "new@example.com")
        self.assertEqual(EmailAddress.objects.filter(user=self.user).count(), 1)

    def test_a_failed_swap_leaves_the_verified_address_in_place(self):
        self.request_new_address()
        path = urlparse(self.link_from_email()).path
        # Someone claims the address between asking for the link and opening it.
        User.objects.create_user(
            "squatter", email="new@example.com", password=self.password
        )

        response = self.client.get(path)

        self.assertRedirects(
            response,
            reverse("profile") + "?tab=settings",
            fetch_redirect_response=False,
        )
        self.user.refresh_from_db()
        self.assertEqual(self.user.email, "buyer@example.com")
        address = EmailAddress.objects.get(user=self.user)
        self.assertEqual(address.email, "buyer@example.com")
        self.assertTrue(address.verified)
        self.assertEqual(EmailAddress.objects.filter(user=self.user).count(), 1)


class FollowTests(TestCase):
    """The follow toggle and the count it feeds on the shopfront."""

    def setUp(self):
        self.farmer = User.objects.create_user(
            "seller",
            email="seller@example.com",
            password="temporary-pass-1",
        )
        self.farmer.profile.role = Profile.Role.FARMER
        self.farmer.profile.save(update_fields=["role"])
        self.buyer = User.objects.create_user(
            "shopper",
            email="shopper@example.com",
            password="temporary-pass-1",
        )
        self.url = reverse("follow_toggle", args=[self.farmer.username])
        self.shopfront = reverse("farmer_profile", args=[self.farmer.username])

    def test_follow_then_unfollow(self):
        self.client.force_login(self.buyer)

        self.assertRedirects(self.client.post(self.url), self.shopfront)
        self.assertTrue(
            Follow.objects.filter(
                follower=self.buyer, farmer=self.farmer
            ).exists()
        )

        self.assertRedirects(self.client.post(self.url), self.shopfront)
        self.assertFalse(
            Follow.objects.filter(
                follower=self.buyer, farmer=self.farmer
            ).exists()
        )

    def test_shopfront_shows_the_count_and_the_following_state(self):
        Follow.objects.create(follower=self.buyer, farmer=self.farmer)
        self.client.force_login(self.buyer)

        response = self.client.get(self.shopfront)

        self.assertContains(response, "1 follower")
        self.assertContains(response, "Following")

    def test_anonymous_visitors_get_a_login_link(self):
        response = self.client.get(self.shopfront)

        self.assertContains(response, "Log in to follow")
        self.assertNotContains(response, "Following")

    def test_anonymous_post_redirects_to_login(self):
        response = self.client.post(self.url)

        self.assertRedirects(
            response,
            f"{reverse('account_login')}?next={self.url}",
        )

    def test_you_cannot_follow_yourself(self):
        self.client.force_login(self.farmer)

        self.assertEqual(self.client.post(self.url).status_code, 403)

    def test_a_buyer_cannot_be_followed(self):
        buyer_profile = reverse(
            "farmer_profile", args=[self.buyer.username]
        )
        self.client.force_login(self.farmer)

        self.assertEqual(self.client.get(buyer_profile).status_code, 404)

    def test_the_owner_previewing_their_shopfront_gets_no_follow_button(self):
        self.client.force_login(self.farmer)

        response = self.client.get(self.shopfront)

        self.assertNotContains(response, self.url)
        self.assertContains(response, "0 followers")

    def test_the_button_sends_the_state_and_the_tab(self):
        import re

        self.client.force_login(self.buyer)

        response = self.client.get(self.shopfront, {"tab": "reviews"})

        # The header's language form also carries a `next`; scope this to the
        # follow form itself.
        forms = re.findall(
            r"<form\b.*?</form>", response.content.decode(), re.S
        )
        follow_form = next(
            form for form in forms if 'name="follow"' in form
        )
        self.assertIn('name="follow" value="1"', follow_form)
        self.assertIn('name="tab" value="reviews"', follow_form)
        self.assertNotIn('name="next"', follow_form)

    def test_following_twice_leaves_one_follow(self):
        self.client.force_login(self.buyer)

        self.client.post(self.url, {"follow": "1"})
        self.client.post(self.url, {"follow": "1"})

        self.assertEqual(Follow.objects.count(), 1)

    def test_unfollowing_twice_removes_the_follow_once(self):
        Follow.objects.create(follower=self.buyer, farmer=self.farmer)
        self.client.force_login(self.buyer)

        self.client.post(self.url, {"follow": "0"})
        self.client.post(self.url, {"follow": "0"})

        self.assertFalse(Follow.objects.exists())

    def test_following_returns_to_the_tab_it_came_from(self):
        self.client.force_login(self.buyer)

        response = self.client.post(
            self.url, {"follow": "1", "tab": "reviews"}
        )

        self.assertRedirects(response, f"{self.shopfront}?tab=reviews")

    def test_an_unknown_tab_falls_back_to_the_shopfront(self):
        self.client.force_login(self.buyer)

        for tab in ("settings", "https://example.org/phish", "../profile"):
            response = self.client.post(
                self.url, {"follow": "1", "tab": tab}
            )

            self.assertRedirects(response, self.shopfront)
            Follow.objects.all().delete()

    @override_settings(
        FOLLOW_RATE=(2, 60), MARKETPLACE_RATE_LIMITS_ENABLED=True
    )
    def test_follow_changes_are_capped(self):
        from django.core.cache import cache

        cache.clear()
        self.client.force_login(self.buyer)

        self.client.post(self.url, {"follow": "1"})
        self.client.post(self.url, {"follow": "0"})
        response = self.client.post(self.url, {"follow": "1"})

        self.assertEqual(response.status_code, 429)


@override_settings(STAFF_MFA_REQUIRED=False)
class MarketOfficerTests(TestCase):
    """An officer reads the market data and cannot trade."""

    def setUp(self):
        user_model = get_user_model()
        self.officer = user_model.objects.create_user(
            username="officer-one",
            email="officer@example.com",
            password="temporary-pass-1",
        )
        self.officer.profile.role = Profile.Role.MARKET_OFFICER
        self.officer.profile.save(update_fields=["role"])
        self.farmer = user_model.objects.create_user(
            username="officer-farmer",
            email="officer-farmer@example.com",
            password="temporary-pass-1",
        )
        self.farmer.profile.role = Profile.Role.FARMER
        self.farmer.profile.save(update_fields=["role"])

    def test_an_officer_holds_the_market_data_and_nothing_else(self):
        from config.permissions import (
            CREATE_STAFF,
            MANAGE_MARKET_DATA,
            MODERATE_LISTINGS,
            has_capability,
        )

        self.assertTrue(has_capability(self.officer, MANAGE_MARKET_DATA))
        self.assertFalse(has_capability(self.officer, MODERATE_LISTINGS))
        self.assertFalse(has_capability(self.officer, CREATE_STAFF))

    def test_an_officer_reads_the_pricing_queue_and_the_report(self):
        self.client.force_login(self.officer)

        self.assertEqual(self.client.get(reverse("staff_flags")).status_code, 200)
        self.assertEqual(
            self.client.get(reverse("staff_analytics")).status_code, 200
        )

    def test_an_officer_is_refused_the_moderation_pages(self):
        self.client.force_login(self.officer)

        for name in ("staff_users", "staff_monitor", "staff_reports"):
            with self.subTest(name=name):
                self.assertEqual(self.client.get(reverse(name)).status_code, 403)

    def test_a_farmer_is_refused_the_staff_pages(self):
        self.client.force_login(self.farmer)

        self.assertEqual(
            self.client.get(reverse("staff_analytics")).status_code, 403
        )

    def test_an_officer_cannot_become_a_farmer(self):
        self.client.force_login(self.officer)

        response = self.client.post(reverse("become_farmer"), follow=True)

        self.officer.profile.refresh_from_db()
        self.assertEqual(self.officer.profile.role, Profile.Role.MARKET_OFFICER)
        self.assertContains(response, "cannot sell")

    def test_an_officer_cannot_create_a_listing(self):
        self.client.force_login(self.officer)

        self.assertEqual(self.client.get(reverse("listing_create")).status_code, 403)

    def test_the_profile_offers_no_marketplace_heading(self):
        self.client.force_login(self.officer)

        response = self.client.get(reverse("profile"))

        self.assertEqual(response.context["review_sections"], [])
        self.assertIsNone(response.context["rating_role_label"])
        self.assertContains(response, "Market data officer")

    def test_signup_does_not_offer_the_officer_role(self):
        from .forms import SignupForm

        values = [value for value, _label in SignupForm().fields["role"].choices]

        self.assertNotIn(Profile.Role.MARKET_OFFICER, values)

    def test_the_social_role_url_refuses_an_officer(self):
        response = self.client.get(
            reverse("social_signup_start", args=["google", "officer"])
        )

        self.assertEqual(response.status_code, 404)


class RoleWriterTests(TestCase):
    """The role is one column, written in one place."""

    def setUp(self):
        self.user = get_user_model().objects.create_user(
            username="role-writer",
            email="role-writer@example.com",
            password="temporary-pass-1",
        )

    def test_each_pairing_leaves_exactly_one_role(self):
        pairs = [
            (Profile.Role.BUYER, Profile.Role.FARMER),
            (Profile.Role.FARMER, Profile.Role.BUYER),
            (Profile.Role.BUYER, Profile.Role.MARKET_OFFICER),
            (Profile.Role.MARKET_OFFICER, Profile.Role.FARMER),
        ]

        for first, second in pairs:
            with self.subTest(first=first, second=second):
                self.user.profile.set_role(first)
                self.user.profile.set_role(second)
                self.user.profile.refresh_from_db()

                self.assertEqual(self.user.profile.role, second)

    def test_a_role_outside_the_choices_is_refused(self):
        self.user.profile.set_role(Profile.Role.BUYER)

        with self.assertRaises(ValueError):
            self.user.profile.set_role("admin")

        self.user.profile.refresh_from_db()
        self.assertEqual(self.user.profile.role, Profile.Role.BUYER)

    def test_signup_uses_the_same_writer(self):
        from .forms import save_profile_role

        save_profile_role(self.user, Profile.Role.FARMER)

        self.user.profile.refresh_from_db()
        self.assertEqual(self.user.profile.role, Profile.Role.FARMER)


class ProfileAttributeTests(TestCase):
    """Each role is asked only for the profile fields it owns."""

    def setUp(self):
        self.user = get_user_model().objects.create_user(
            username="attribute-user",
            email="attribute@example.com",
            password="temporary-pass-1",
        )
        self.client.force_login(self.user)

    def make_market(self):
        from listings.models import PublicMarket

        return PublicMarket.objects.create(
            osm_type="node",
            osm_id=9001,
            name="Lucena Public Market",
            latitude="13.9370",
            longitude="121.6170",
            city_name="Lucena City",
            province_name="Quezon",
        )

    def test_a_buyer_is_asked_for_a_market_and_a_barangay(self):
        from .forms import ProfileForm

        form = ProfileForm(instance=self.user.profile)

        self.assertIn("preferred_market", form.fields)
        self.assertIn("barangay", form.fields)
        self.assertNotIn("farm_name", form.fields)
        self.assertNotIn("farm_size", form.fields)

    def test_a_farmer_is_asked_for_the_farm_and_a_barangay(self):
        from .forms import ProfileForm

        self.user.profile.set_role(Profile.Role.FARMER)

        form = ProfileForm(instance=self.user.profile)

        self.assertIn("farm_name", form.fields)
        self.assertIn("farm_size", form.fields)
        self.assertIn("barangay", form.fields)
        self.assertNotIn("preferred_market", form.fields)

    def test_an_officer_is_asked_for_no_marketplace_field(self):
        from .forms import ProfileForm

        self.user.profile.set_role(Profile.Role.MARKET_OFFICER)

        form = ProfileForm(instance=self.user.profile)

        self.assertIn("barangay", form.fields)
        self.assertNotIn("farm_name", form.fields)
        self.assertNotIn("preferred_market", form.fields)

    def test_a_buyer_stores_a_market_and_ignores_a_posted_farm(self):
        market = self.make_market()

        response = self.client.post(
            reverse("profile"),
            {
                "display_name": "Market buyer",
                "barangay": "Market View",
                "preferred_market": str(market.pk),
                "farm_name": "Sneaky Farm",
                "farm_size": "10",
                "email_notifications": "on",
            },
        )

        self.assertEqual(response.status_code, 302)
        self.user.profile.refresh_from_db()
        self.assertEqual(self.user.profile.barangay, "Market View")
        self.assertEqual(self.user.profile.preferred_market_id, market.pk)
        self.assertEqual(self.user.profile.farm_name, "")
        self.assertIsNone(self.user.profile.farm_size)

    def test_a_farmer_stores_the_farm_name_and_size(self):
        self.user.profile.set_role(Profile.Role.FARMER)

        self.client.post(
            reverse("profile"),
            {
                "display_name": "Farm",
                "barangay": "Ibabang Dupay",
                "farm_name": "Santos Farm",
                "farm_size": "2.50",
                "email_notifications": "on",
            },
        )

        self.user.profile.refresh_from_db()
        self.assertEqual(self.user.profile.farm_name, "Santos Farm")
        self.assertEqual(str(self.user.profile.farm_size), "2.50")

    def test_a_negative_farm_size_is_refused(self):
        self.user.profile.set_role(Profile.Role.FARMER)

        response = self.client.post(
            reverse("profile"),
            {
                "display_name": "Farm",
                "farm_size": "-1",
                "email_notifications": "on",
            },
        )

        self.assertEqual(response.status_code, 200)
        self.user.profile.refresh_from_db()
        self.assertIsNone(self.user.profile.farm_size)


class BarangayFromListingTests(TestCase):
    """The first published listing fills the barangay once."""

    def setUp(self):
        self.farmer = get_user_model().objects.create_user(
            username="barangay-farmer",
            email="barangay-farmer@example.com",
            password="temporary-pass-1",
        )
        self.farmer.profile.set_role(Profile.Role.FARMER)

    def listing(self, status=None, location="Market View, Lucena City, Quezon"):
        from listings.models import Listing

        return SimpleNamespace(
            status=status or Listing.Status.ACTIVE,
            meetup_location=location,
        )

    def test_the_first_published_listing_fills_the_barangay(self):
        from accounts.locations import capture_barangay
        from listings.models import PhilippinePlace

        place = SimpleNamespace(
            level=PhilippinePlace.Level.BARANGAY, name="Market View"
        )

        with mock.patch(
            "listings.locations.match_location", return_value=place
        ):
            changed = capture_barangay(self.farmer.profile, self.listing())

        self.assertTrue(changed)
        self.farmer.profile.refresh_from_db()
        self.assertEqual(self.farmer.profile.barangay, "Market View")

    def test_a_later_listing_never_overwrites_it(self):
        from accounts.locations import capture_barangay

        self.farmer.profile.barangay = "Ibabang Dupay"
        self.farmer.profile.save(update_fields=["barangay"])

        with mock.patch("listings.locations.match_location") as match:
            changed = capture_barangay(self.farmer.profile, self.listing())

        self.assertFalse(changed)
        match.assert_not_called()
        self.farmer.profile.refresh_from_db()
        self.assertEqual(self.farmer.profile.barangay, "Ibabang Dupay")

    def test_a_city_match_leaves_the_barangay_empty(self):
        from accounts.locations import capture_barangay
        from listings.models import PhilippinePlace

        place = SimpleNamespace(
            level=PhilippinePlace.Level.MUNICIPALITY, name="Lucena City"
        )

        with mock.patch(
            "listings.locations.match_location", return_value=place
        ):
            changed = capture_barangay(
                self.farmer.profile, self.listing(location="Lucena City")
            )

        self.assertFalse(changed)
        self.farmer.profile.refresh_from_db()
        self.assertEqual(self.farmer.profile.barangay, "")

    def test_a_draft_teaches_nothing(self):
        from accounts.locations import capture_barangay
        from listings.models import Listing

        with mock.patch("listings.locations.match_location") as match:
            changed = capture_barangay(
                self.farmer.profile,
                self.listing(status=Listing.Status.DRAFT),
            )

        self.assertFalse(changed)
        match.assert_not_called()

    def test_the_about_row_prefers_the_stored_barangay(self):
        from accounts.views import _profile_location

        self.farmer.profile.barangay = "Market View"
        self.farmer.profile.save(update_fields=["barangay"])

        self.assertEqual(_profile_location(self.farmer), "Market View")


@override_settings(STAFF_MFA_REQUIRED=False)
class DeactivateAccountTests(TestCase):
    """The owner closes the account, after proving it is the owner."""

    def setUp(self):
        self.user = get_user_model().objects.create_user(
            username="close-me",
            email="close-me@example.com",
            password="temporary-pass-1",
        )
        self.url = reverse("profile_deactivate")

    def test_a_wrong_password_changes_nothing(self):
        self.client.force_login(self.user)

        response = self.client.post(
            self.url, {"password": "not-my-password"}, follow=True
        )

        self.user.refresh_from_db()
        self.assertTrue(self.user.is_active)
        self.assertIsNone(self.user.profile.deactivated_at)
        self.assertContains(response, "not correct")

    def test_the_owner_closes_the_account(self):
        self.client.force_login(self.user)

        response = self.client.post(
            self.url, {"password": "temporary-pass-1"}
        )

        self.assertEqual(response.status_code, 302)
        self.user.refresh_from_db()
        self.assertFalse(self.user.is_active)
        self.assertFalse(self.user.has_usable_password())
        self.assertEqual(self.user.profile.deactivated_by_id, self.user.pk)
        self.assertIsNotNone(self.user.profile.deactivated_at)
        # The session is gone, not just the login rights.
        self.assertEqual(self.client.get(reverse("profile")).status_code, 302)

    def test_a_passwordless_account_types_its_username(self):
        self.user.set_unusable_password()
        self.user.save(update_fields=["password"])
        self.client.force_login(self.user)

        refused = self.client.post(
            self.url, {"username": "someone-else"}, follow=True
        )

        self.user.refresh_from_db()
        self.assertTrue(self.user.is_active)
        self.assertContains(refused, "Type your username")

        self.client.post(self.url, {"username": "close-me"})

        self.user.refresh_from_db()
        self.assertFalse(self.user.is_active)

    def test_a_get_request_is_refused(self):
        self.client.force_login(self.user)

        self.assertEqual(self.client.get(self.url).status_code, 405)

    def test_one_account_closes_only_itself(self):
        other = get_user_model().objects.create_user(
            username="other-close",
            email="other-close@example.com",
            password="temporary-pass-1",
        )
        self.client.force_login(other)

        self.client.post(self.url, {"password": "temporary-pass-1"})

        self.user.refresh_from_db()
        other.refresh_from_db()
        self.assertTrue(self.user.is_active)
        self.assertFalse(other.is_active)


class BuyerReviewsSurviveSellingTests(TestCase):
    """A buyer who starts selling keeps the rating they earned."""

    def setUp(self):
        user_model = get_user_model()
        self.buyer = user_model.objects.create_user(
            username="review-buyer",
            email="review-buyer@example.com",
            password="temporary-pass-1",
        )
        self.farmer = user_model.objects.create_user(
            username="review-farmer",
            email="review-farmer@example.com",
            password="temporary-pass-1",
        )
        self.farmer.profile.set_role(Profile.Role.FARMER)

    def test_the_buyer_review_survives_the_switch_to_selling(self):
        from chat.models import Conversation, Offer
        from listings.models import Category, Listing
        from reviews.models import Review

        category = Category.objects.create(name="Review Produce")
        listing = Listing.objects.create(
            available_on="2026-12-01",
            farmer=self.farmer,
            category=category,
            title="Review tomatoes",
            description="Fresh from the farm.",
            price="100.00",
            stock_quantity="5",
            meetup_location="Public market",
            status=Listing.Status.ACTIVE,
        )
        conversation = Conversation.objects.create(
            listing=listing,
            listing_title=listing.title,
            buyer=self.buyer,
            farmer=self.farmer,
        )
        offer = Offer.objects.create(
            conversation=conversation,
            buyer=self.buyer,
            unit_price="90.00",
            unit="kg",
            quantity="2",
            listing_price="100.00",
            status=Offer.Status.ACCEPTED,
        )
        Review.objects.create(
            offer=offer,
            reviewer=self.farmer,
            reviewee=self.buyer,
            role=Review.Role.BUYER,
            rating=5,
        )

        self.buyer.profile.set_role(Profile.Role.FARMER)
        self.client.force_login(self.buyer)

        response = self.client.get(reverse("profile"))

        sections = response.context["review_sections"]
        self.assertEqual(
            [section["role"] for section in sections],
            [Review.Role.SELLER, Review.Role.BUYER],
        )
        self.assertEqual(response.context["buyer_review_count"], 1)
        self.assertContains(response, "As a buyer")
        self.assertContains(response, "As a seller")


class PrivacyNoticeTests(TestCase):
    """The notice names the data, and signup points at it."""

    def test_the_notice_names_what_is_collected(self):
        response = self.client.get(reverse("privacy_notice"))

        self.assertEqual(response.status_code, 200)
        for phrase in (
            "RA 10173",
            "Email address",
            "Barangay",
            "chat messages",
            "How long it is kept",
        ):
            with self.subTest(phrase=phrase):
                self.assertContains(response, phrase)

    def test_signup_shows_the_notice_before_creating_the_account(self):
        response = self.client.get(reverse("account_signup"))

        self.assertContains(response, reverse("privacy_notice"))
        self.assertContains(response, "privacy notice")

    def test_the_notice_explains_how_the_account_is_protected(self):
        response = self.client.get(reverse("privacy_notice"))

        self.assertContains(response, 'id="security"')
        for phrase in (
            "lock it for 15 minutes",
            "two-factor authenticator",
            "HTTPS",
        ):
            with self.subTest(phrase=phrase):
                self.assertContains(response, phrase)


class DeleteAccountTests(TestCase):
    """Deleting hides the person and keeps the deal readable."""

    def setUp(self):
        self.user = get_user_model().objects.create_user(
            username="delete-me",
            email="delete-me@example.com",
            password="temporary-pass-1",
        )
        self.user.profile.display_name = "Ana Santos"
        self.user.profile.barangay = "Market View"
        self.user.profile.save(update_fields=["display_name", "barangay"])
        self.url = reverse("profile_delete")

    def profile(self):
        return Profile.objects.get(user=self.user)

    def make_listing(self):
        from listings.models import Category, Listing

        category, _ = Category.objects.get_or_create(name="Delete Produce")
        return Listing.objects.create(
            available_on="2026-12-01",
            farmer=self.user,
            category=category,
            title="Delete carrots",
            description="Fresh.",
            price="10.00",
            stock_quantity="5",
            meetup_location="Public market",
            status=Listing.Status.ACTIVE,
        )

    def test_a_wrong_password_changes_nothing(self):
        self.client.force_login(self.user)

        response = self.client.post(self.url, {"password": "nope"}, follow=True)

        self.user.refresh_from_db()
        self.assertTrue(self.user.is_active)
        self.assertEqual(self.user.email, "delete-me@example.com")
        self.assertContains(response, "not correct")

    def test_deletion_anonymizes_the_account(self):
        from listings.models import Listing

        listing = self.make_listing()
        self.client.force_login(self.user)

        self.client.post(self.url, {"password": "temporary-pass-1"})

        self.user.refresh_from_db()
        profile = self.profile()
        self.assertFalse(self.user.is_active)
        self.assertEqual(self.user.email, f"deleted-{self.user.pk}@invalid")
        self.assertEqual(self.user.username, f"deleted-{self.user.pk}")
        self.assertEqual(profile.display_name, "")
        self.assertEqual(profile.barangay, "")
        self.assertEqual(profile.public_name, "Deleted account")
        self.assertIsNotNone(profile.deleted_at)
        listing.refresh_from_db()
        self.assertEqual(listing.status, Listing.Status.ARCHIVED)
        # The session is gone too.
        self.assertEqual(self.client.get(reverse("profile")).status_code, 302)

    def test_a_second_deletion_is_a_no_op(self):
        from accounts.deletion import anonymize_account

        self.assertTrue(anonymize_account(self.user))
        self.user.refresh_from_db()
        email = self.user.email

        self.assertFalse(anonymize_account(self.user))

        self.user.refresh_from_db()
        self.assertEqual(self.user.email, email)


class LoginLockoutTests(TestCase):
    def setUp(self):
        from allauth.account.models import EmailAddress

        from accounts.models import User

        self.user = User.objects.create_user(
            "locked-farmer",
            email="locked-farmer@example.com",
            password="correct-pass-1",
        )
        EmailAddress.objects.create(
            user=self.user,
            email=self.user.email,
            verified=True,
            primary=True,
        )

    def attempt(self, password):
        from django.urls import reverse

        return self.client.post(
            reverse("account_login"),
            {"login": self.user.email, "password": password},
        )

    def lock(self):
        from datetime import timedelta

        from django.utils import timezone

        profile = self.user.profile
        profile.failed_login_count = 5
        profile.locked_until = timezone.now() + timedelta(minutes=10)
        profile.save(update_fields=["failed_login_count", "locked_until"])

    def test_five_failures_lock_the_account(self):
        for _ in range(5):
            self.attempt("wrong-pass")

        self.user.profile.refresh_from_db()
        self.assertTrue(self.user.profile.is_locked)
        response = self.attempt("correct-pass-1")
        self.assertContains(response, "Too many failed sign-ins")
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_the_lock_times_out(self):
        from datetime import timedelta

        from django.utils import timezone

        profile = self.user.profile
        profile.failed_login_count = 5
        profile.locked_until = timezone.now() - timedelta(minutes=1)
        profile.save(update_fields=["failed_login_count", "locked_until"])

        response = self.attempt("correct-pass-1")

        self.assertEqual(response.status_code, 302)
        self.assertIn("_auth_user_id", self.client.session)

    @override_settings(STAFF_MFA_REQUIRED=False)
    def test_staff_unlock_clears_the_lock(self):
        from django.urls import reverse

        from accounts.models import User

        from allauth.account.models import EmailAddress

        staff = User.objects.create_user(
            "lockout-staff",
            email="lockout-staff@example.com",
            password="temporary-pass-1",
            is_staff=True,
        )
        EmailAddress.objects.create(
            user=staff,
            email=staff.email,
            verified=True,
            primary=True,
        )
        self.lock()
        self.client.force_login(staff)

        response = self.client.post(
            reverse("staff_user_unlock", args=[self.user.pk])
        )

        self.assertEqual(response.status_code, 302)
        self.user.profile.refresh_from_db()
        self.assertFalse(self.user.profile.is_locked)
        self.assertEqual(self.user.profile.failed_login_count, 0)

    def test_a_password_reset_clears_the_lock(self):
        from accounts import lockout

        self.lock()

        lockout.clear(self.user)

        self.user.profile.refresh_from_db()
        self.assertFalse(self.user.profile.is_locked)
        self.assertEqual(self.user.profile.failed_login_count, 0)

    @override_settings(
        STAFF_MFA_REQUIRED=False,
        ACCOUNT_RATE_LIMITS={"login_failed": "10/m/ip,5/5m/key"},
    )
    def test_staff_unlock_also_lifts_the_provider_sign_in_throttle(self):
        from django.core.cache import cache
        from django.urls import reverse

        from accounts.models import User

        from allauth.account.models import EmailAddress

        cache.clear()
        staff = User.objects.create_user(
            "throttle-staff",
            email="throttle-staff@example.com",
            password="temporary-pass-1",
            is_staff=True,
        )
        EmailAddress.objects.create(
            user=staff,
            email=staff.email,
            verified=True,
            primary=True,
        )
        for _ in range(5):
            self.attempt("wrong-pass")
        self.client.force_login(staff)

        response = self.client.post(
            reverse("staff_user_unlock", args=[self.user.pk])
        )

        self.assertEqual(response.status_code, 302)
        # allauth separately throttles failed sign-ins per email. An unlock
        # that leaves that counter behind still refuses the right password.
        self.client.logout()
        response = self.attempt("correct-pass-1")
        self.assertEqual(response.status_code, 302)
        self.assertIn("_auth_user_id", self.client.session)

    def test_a_failure_after_timeout_starts_a_new_count(self):
        from datetime import timedelta

        from django.utils import timezone

        from accounts import lockout

        profile = self.user.profile
        profile.failed_login_count = 5
        profile.locked_until = timezone.now() - timedelta(minutes=1)
        profile.save(update_fields=["failed_login_count", "locked_until"])

        lockout.register_failure(self.user.email)

        profile.refresh_from_db()
        self.assertEqual(profile.failed_login_count, 1)
        self.assertFalse(profile.is_locked)


@override_settings(STAFF_MFA_REQUIRED=False)
class AdminLoginLockoutTests(TestCase):
    def setUp(self):
        self.staff = User.objects.create_user(
            "admin-locked",
            email="admin-locked@example.com",
            password="correct-pass-1",
            is_staff=True,
        )

    def lock(self):
        profile = self.staff.profile
        profile.failed_login_count = 5
        profile.locked_until = timezone.now() + timedelta(minutes=10)
        profile.save(update_fields=["failed_login_count", "locked_until"])

    def test_a_locked_staff_account_cannot_use_the_admin_login(self):
        self.lock()

        response = self.client.post(
            reverse("admin:login"),
            {"username": self.staff.email, "password": "correct-pass-1"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Too many failed sign-ins")
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_admin_failures_are_counted(self):
        for _ in range(5):
            self.client.post(
                reverse("admin:login"),
                {"username": self.staff.email, "password": "wrong-pass"},
            )

        self.staff.profile.refresh_from_db()
        self.assertTrue(self.staff.profile.is_locked)
        self.assertEqual(self.staff.profile.failed_login_count, 5)

    def test_a_successful_admin_login_clears_the_count(self):
        profile = self.staff.profile
        profile.failed_login_count = 4
        profile.save(update_fields=["failed_login_count"])

        response = self.client.post(
            reverse("admin:login"),
            {"username": self.staff.email, "password": "correct-pass-1"},
        )

        self.assertEqual(response.status_code, 302)
        profile.refresh_from_db()
        self.assertEqual(profile.failed_login_count, 0)

    def test_social_login_refuses_a_locked_account(self):
        from allauth.core.exceptions import ImmediateHttpResponse

        from .adapters import SocialAccountAdapter

        self.lock()
        sociallogin = SimpleNamespace(user=self.staff)

        with self.assertRaises(ImmediateHttpResponse):
            SocialAccountAdapter().pre_social_login(
                RequestFactory().get("/"), sociallogin
            )


class AuthLoggingTests(TestCase):
    def setUp(self):
        from accounts.models import User

        self.user = User.objects.create_user(
            "auth-logged",
            email="auth-logged@example.com",
            password="temporary-pass-1",
        )

    def test_a_successful_sign_in_is_logged_without_credentials(self):
        from django.contrib.auth.signals import user_logged_in
        from django.test import RequestFactory

        request = RequestFactory().post(
            "/accounts/login/", REMOTE_ADDR="10.9.8.7"
        )

        with self.assertLogs("security", level="INFO") as logs:
            user_logged_in.send(sender=None, request=request, user=self.user)

        self.assertIn(f"user={self.user.pk}", logs.output[0])
        self.assertIn("ip=10.9.8.7", logs.output[0])
        self.assertNotIn(self.user.email, logs.output[0])
        self.assertNotIn(self.user.username, logs.output[0])


class PackagedAllauthPageTests(TestCase):
    """allauth's own screens wear the marketplace markup, not bare HTML."""

    def setUp(self):
        self.user = User.objects.create_user(
            "buyer", email="buyer@example.com", password="temporary-pass-1"
        )
        EmailAddress.objects.create(
            user=self.user, email=self.user.email, verified=True, primary=True
        )
        self.client.force_login(self.user)

    def test_the_email_page_renders_in_marketplace_markup(self):
        response = self.client.get(reverse("account_email"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'class="allauth-h1"')
        self.assertContains(response, 'class="allauth-form"')
        self.assertContains(response, "allauth-button")

    def test_the_password_page_renders_in_marketplace_markup(self):
        response = self.client.get(reverse("account_change_password"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'class="allauth-field"')
        self.assertContains(response, "allauth-button")

    def test_the_mfa_page_renders_as_cards(self):
        response = self.client.get(reverse("mfa_index"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "allauth-panel")


class TranslationEditorTests(TestCase):
    """The Filipino catalog is edited in the browser, by staff only."""

    def setUp(self):
        self.staff = User.objects.create_user(
            "translator",
            email="translator@example.com",
            password="temporary-pass-1",
            is_staff=True,
        )
        self.buyer = User.objects.create_user(
            "browser", email="browser@example.com", password="temporary-pass-1"
        )

    def catalog_url(self):
        # Built from the route name: the admin path changes with settings.
        return reverse("rosetta-file-list", kwargs={"po_filter": "project"})

    @override_settings(STAFF_MFA_REQUIRED=False)
    def test_a_staff_account_opens_the_catalog(self):
        self.client.force_login(self.staff)

        response = self.client.get(self.catalog_url())

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "django.po")

    def test_a_buyer_is_sent_to_the_login_page(self):
        self.client.force_login(self.buyer)

        response = self.client.get(self.catalog_url())

        self.assertEqual(response.status_code, 302)
        self.assertIn("/accounts/login/", response["Location"])


@override_settings(STAFF_MFA_REQUIRED=False)
class AdminLoginThemeTests(TestCase):
    """The admin login page must draw the theme's inputs, not bare boxes.

    The marketplace replaces `admin.site.login_form` to reuse the sign-in
    lockout. Subclassing Django's form alone dropped the widget classes the
    admin theme adds, so the username and password boxes rendered with no
    border and no background: the page showed two labels and a button.
    """

    def test_the_login_fields_carry_the_theme_classes(self):
        from accounts.admin_forms import MarketplaceAdminAuthenticationForm

        form = MarketplaceAdminAuthenticationForm()

        self.assertTrue(form.fields["username"].widget.attrs.get("class"))
        self.assertTrue(form.fields["password"].widget.attrs.get("class"))

    def test_the_rendered_login_page_styles_both_inputs(self):
        response = self.client.get(reverse("admin:login"))
        html = response.content.decode()

        for name in ("username", "password"):
            tag = re.search(r'<input[^>]*name="%s"[^>]*>' % name, html)
            with self.subTest(field=name):
                self.assertIsNotNone(tag)
                self.assertIn("class=", tag.group(0))

import io
import shutil
import tempfile
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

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
from django.core.exceptions import ValidationError
from django.core.files.base import ContentFile
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import IntegrityError, transaction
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
from .models import Profile, UsernameHistory, User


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
                "password1": self.password,
                "password2": self.password,
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "That username is reserved.")
        self.assertFalse(
            User.objects.filter(email="reserved-handle@example.com").exists()
        )

    def test_signup_creates_user_profile_and_verification_email(self):
        response = self.client.post(
            reverse("account_signup"),
            {
                "role": Profile.Role.BUYER,
                "email": "new@example.com",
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
                "password1": self.password,
                "password2": self.password,
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "This field is required.")
        self.assertFalse(User.objects.filter(email="no-role@example.com").exists())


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
        self.assertContains(response, "My listings")

    def test_buyer_sees_the_upgrade_link(self):
        self.client.force_login(self.user)

        response = self.client.get(reverse("listings"))

        self.assertContains(response, "Become a farmer")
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

    def test_farmer_navigation_shows_selling_links(self):
        self.client.force_login(self.farmer)

        response = self.client.get(reverse("profile"))

        self.assertContains(response, "Sell produce")
        self.assertContains(response, "My listings")
        self.assertContains(response, "Log out")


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

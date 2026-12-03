from allauth.account.forms import LoginForm as AllauthLoginForm
from allauth.account.forms import ResetPasswordForm as AllauthResetPasswordForm
from allauth.account.forms import ResetPasswordKeyForm as AllauthResetPasswordKeyForm
from allauth.account.forms import SignupForm as AllauthSignupForm
from allauth.core import context as allauth_context
from allauth.socialaccount.forms import SignupForm as AllauthSocialSignupForm
from django import forms
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import UploadedFile
from django.db import transaction

from config.images import MAX_IMAGE_BYTES, scrub_image

from . import lockout, usernames
from .models import Profile

SOCIAL_SIGNUP_ROLE_SESSION_KEY = "social_signup_role"
USERNAME_HELP_TEXT = (
    f"{usernames.USERNAME_MIN_LENGTH}-{usernames.USERNAME_MAX_LENGTH} "
    "characters. Letters, numbers, underscores, and hyphens. "
    "Leave blank and we'll generate one."
)


def configure_username_field(form):
    """Make allauth's optional username field match the marketplace policy."""

    field = form.fields.get("username")
    if field is None:
        return
    field.min_length = usernames.USERNAME_MIN_LENGTH
    field.max_length = usernames.USERNAME_MAX_LENGTH
    # allauth's field ships minlength=1, which would win over the field rule.
    field.widget.attrs["minlength"] = str(usernames.USERNAME_MIN_LENGTH)
    field.widget.attrs["maxlength"] = str(usernames.USERNAME_MAX_LENGTH)
    field.help_text = USERNAME_HELP_TEXT


def configure_auth_widgets(form):
    """Apply the shared auth page labels, classes, and placeholders."""

    field = form.fields.get("email")
    if field is not None:
        field.label = "Email"
        field.widget.attrs.update(
            {
                "class": "auth-input",
                "placeholder": "Email Address",
                "autocomplete": "email",
            }
        )

    field = form.fields.get("username")
    if field is not None:
        field.label = "Username (optional)"
        field.widget.attrs.update(
            {
                "class": "auth-input",
                "placeholder": "e.g. farm_shop",
                "autocomplete": "username",
            }
        )

    password_fields = (
        ("password1", "Password", "Password"),
        ("password2", "Confirm password", "Confirm password"),
    )
    for name, label, placeholder in password_fields:
        field = form.fields.get(name)
        if field is not None:
            field.label = label
            field.widget.attrs.update(
                {
                    "class": "auth-input auth-input-password",
                    "placeholder": placeholder,
                    "autocomplete": "new-password",
                }
            )

    field = form.fields.get("role")
    if field is not None:
        field.label = "Account type"
        field.widget.attrs.update({"class": "auth-input auth-select"})


def account_role_field(*, initial=None):
    # Signup offers the marketplace roles only: the officer role is granted by
    # a super-administrator, never chosen by the person creating the account.
    choices = [
        (value, label)
        for value, label in Profile.Role.choices
        if value != Profile.Role.MARKET_OFFICER
    ]
    return forms.ChoiceField(
        choices=[("", "Account type"), *choices],
        label="Account type",
        initial=initial,
        widget=forms.Select(attrs={"class": "auth-input auth-select"}),
        help_text="Choose Farmer if you want to sell produce.",
    )


def save_profile_role(user, role):
    """Signup's entry point; the model owns the only-writer rule."""

    user.profile.set_role(role)


def save_profile_identity(user, role, display_name=""):
    """Signup writes the role and the public name in one step.

    The display name is what every card and chat shows, so a blank one would
    leave the account as "Buyer #12" on its first listing.
    """

    user.profile.set_role(role)
    name = (display_name or "").strip()
    if name:
        user.profile.display_name = name
        user.profile.save(update_fields=["display_name"])


class LoginForm(AllauthLoginForm):
    """allauth's email login with the marketplace auth styling."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["login"].label = "Email"
        self.fields["login"].widget.attrs.update(
            {
                "class": "auth-input",
                "placeholder": "Email Address",
                "autocomplete": "email",
            }
        )
        self.fields["password"].label = "Password"
        self.fields["password"].widget.attrs.update(
            {
                "class": "auth-input auth-input-password",
                "placeholder": "Password",
                "autocomplete": "current-password",
            }
        )
        if "remember" in self.fields:
            self.fields["remember"].label = "Keep me logged in"
            self.fields["remember"].widget.attrs.update(
                {"class": "auth-checkbox-input"}
            )

    def clean(self):
        login = (self.data.get("login") or "").strip()
        if login:
            user = (
                get_user_model()
                .objects.filter(email__iexact=login)
                .first()
            )
            if user is not None and user.profile.is_locked:
                # Spend the same password-hash work as a normal attempt before
                # refusing, so response timing does not confirm the lock.
                password = self.data.get("password")
                if password:
                    user.check_password(password)
                raise forms.ValidationError(lockout.LOCKED_MESSAGE)
        try:
            cleaned = super().clean()
        except forms.ValidationError:
            # Counted here rather than in the login-failed signal: that
            # signal also fires in tests and other callers that must not
            # touch the database. Every failure gets the same message, so
            # the form cannot be used to discover which addresses exist.
            if login:
                lockout.register_failure(login)
            raise forms.ValidationError(lockout.LOCKED_MESSAGE)
        return cleaned


class SignupForm(AllauthSignupForm):
    """allauth's email signup plus the marketplace account type."""

    role = account_role_field()
    display_name = forms.CharField(
        label="Display name",
        max_length=60,
        help_text=(
            "Shown on your listings and profile instead of your username."
        ),
        widget=forms.TextInput(
            attrs={
                "class": "auth-input",
                "placeholder": "e.g. Maria's Farm",
                "autocomplete": "name",
            }
        ),
    )
    field_order = [
        "role",
        "display_name",
        "username",
        "email",
        "password1",
        "password2",
    ]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        configure_username_field(self)
        configure_auth_widgets(self)

    def save(self, request):
        user = super().save(request)
        save_profile_identity(
            user, self.cleaned_data["role"], self.cleaned_data["display_name"]
        )
        return user


class SocialSignupForm(AllauthSocialSignupForm):
    """Social signup keeps the role chosen before leaving for the provider."""

    role = account_role_field()
    field_order = ["role", "username", "email"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        configure_username_field(self)
        configure_auth_widgets(self)
        request = allauth_context.request
        role = request.session.get(SOCIAL_SIGNUP_ROLE_SESSION_KEY) if request else None
        if role in Profile.Role.values:
            self.fields["role"].initial = role

    def save(self, request):
        user = super().save(request)
        save_profile_role(user, self.cleaned_data["role"])
        request.session.pop(SOCIAL_SIGNUP_ROLE_SESSION_KEY, None)
        return user


class UsernameChangeForm(forms.Form):
    username = forms.CharField(
        label="New username",
        min_length=usernames.USERNAME_MIN_LENGTH,
        max_length=usernames.USERNAME_MAX_LENGTH,
        help_text=USERNAME_HELP_TEXT,
        widget=forms.TextInput(
            attrs={
                "autocomplete": "username",
                "maxlength": str(usernames.USERNAME_MAX_LENGTH),
                # Tailwind's preflight removes the native input chrome, so a
                # field without these classes renders as an invisible box.
                "class": (
                    "w-full rounded-xl border border-mist bg-paper px-3.5 py-2.5 "
                    "text-sm text-ink placeholder:text-mute focus:border-leaf "
                    "focus:outline-none focus:ring-2 focus:ring-leaf/40"
                ),
            }
        ),
    )

    def __init__(self, *args, user, **kwargs):
        self.user = user
        super().__init__(*args, **kwargs)
        self.fields["username"].initial = user.username
        # The signup copy offers to generate one when blank; here blank is an
        # error, so drop that sentence.
        self.fields["username"].help_text = (
            f"{usernames.USERNAME_MIN_LENGTH}-{usernames.USERNAME_MAX_LENGTH} "
            "characters. Letters, numbers, underscores, and hyphens."
        )

    def clean_username(self):
        value = usernames.validate_username(self.cleaned_data["username"])
        if value == usernames.normalize_username(self.user.username):
            raise forms.ValidationError("That is already your username.")
        if usernames.username_exists(value):
            raise forms.ValidationError("That username is already taken.")
        return value


class AvatarField(forms.ImageField):
    """Reject oversized profile images before Django hands the file to Pillow."""

    def clean(self, data, initial=None):
        if isinstance(data, UploadedFile) and data.size > MAX_IMAGE_BYTES:
            raise forms.ValidationError("Choose an image smaller than 5 MB.")
        return super().clean(data, initial)


class ProfileForm(forms.ModelForm):
    # Plain FileInput, not ClearableFileInput: the dialog shows the photo
    # itself, so Django's "Currently: <filename>", Clear checkbox and "Change:"
    # label would only be noise. Clearing the cover is its own checkbox.
    avatar = AvatarField(
        required=False,
        widget=forms.FileInput(attrs={"accept": "image/*", "class": "sr-only"}),
    )
    cover = AvatarField(
        required=False,
        widget=forms.FileInput(attrs={"accept": "image/*", "class": "sr-only"}),
    )
    remove_avatar = forms.BooleanField(
        required=False,
        label="Remove profile photo",
        widget=forms.CheckboxInput(
            attrs={"class": "h-4 w-4 rounded border-mist text-leaf focus:ring-leaf"}
        ),
    )
    remove_cover = forms.BooleanField(
        required=False,
        label="Remove cover photo",
        widget=forms.CheckboxInput(
            attrs={"class": "h-4 w-4 rounded border-mist text-leaf focus:ring-leaf"}
        ),
    )

    class Meta:
        model = Profile
        fields = (
            "display_name",
            "barangay",
            "farm_name",
            "farm_size",
            "preferred_market",
            "avatar",
            "remove_avatar",
            "cover",
            "remove_cover",
            "email_notifications",
            "show_google_avatar",
        )
        labels = {
            "display_name": "Display name",
            "barangay": "Barangay",
            "farm_name": "Farm name",
            "farm_size": "Farm size (hectares)",
            "preferred_market": "Preferred market",
            "email_notifications": "Email me when someone messages me",
            "show_google_avatar": "Use my Google profile photo when no photo is uploaded",
        }
        widgets = {
            "display_name": forms.TextInput(
                attrs={
                    "class": (
                        "mt-1.5 w-full rounded-xl border border-mist bg-paper "
                        "px-3.5 py-2.5 text-sm text-ink placeholder:text-mute "
                        "focus:border-leaf focus:outline-none focus:ring-2 "
                        "focus:ring-leaf/40"
                    ),
                    "placeholder": "e.g. Santos Family Farm",
                    "maxlength": "60",
                    "autocomplete": "organization",
                }
            ),
            "barangay": forms.TextInput(
                attrs={
                    "class": (
                        "mt-1.5 w-full rounded-xl border border-mist bg-paper "
                        "px-3.5 py-2.5 text-sm text-ink placeholder:text-mute "
                        "focus:border-leaf focus:outline-none focus:ring-2 "
                        "focus:ring-leaf/40"
                    ),
                    "placeholder": "e.g. Market View",
                    "maxlength": "120",
                    "autocomplete": "address-level3",
                }
            ),
            "farm_name": forms.TextInput(
                attrs={
                    "class": (
                        "mt-1.5 w-full rounded-xl border border-mist bg-paper "
                        "px-3.5 py-2.5 text-sm text-ink placeholder:text-mute "
                        "focus:border-leaf focus:outline-none focus:ring-2 "
                        "focus:ring-leaf/40"
                    ),
                    "placeholder": "e.g. Santos Family Farm",
                    "maxlength": "90",
                }
            ),
            "farm_size": forms.NumberInput(
                attrs={
                    "class": (
                        "mt-1.5 w-full rounded-xl border border-mist bg-paper "
                        "px-3.5 py-2.5 text-sm text-ink placeholder:text-mute "
                        "focus:border-leaf focus:outline-none focus:ring-2 "
                        "focus:ring-leaf/40"
                    ),
                    "step": "0.01",
                    "min": "0",
                    "placeholder": "e.g. 2.5",
                }
            ),
            "preferred_market": forms.Select(
                attrs={
                    "class": (
                        "mt-1.5 w-full rounded-xl border border-mist bg-paper "
                        "px-3.5 py-2.5 text-sm text-ink "
                        "focus:border-leaf focus:outline-none focus:ring-2 "
                        "focus:ring-leaf/40"
                    )
                }
            ),
            "email_notifications": forms.CheckboxInput(
                attrs={"class": "h-4 w-4 rounded border-mist text-leaf focus:ring-leaf"}
            ),
            "show_google_avatar": forms.CheckboxInput(
                attrs={"class": "h-4 w-4 rounded border-mist text-leaf focus:ring-leaf"}
            ),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # ``_post_clean`` replaces the field before ``save`` runs, so keep the
        # stored name now and delete it only after the new one commits.
        self._old_avatar = self.instance.avatar.name if self.instance.pk else ""
        self._old_cover = self.instance.cover.name if self.instance.pk else ""
        self._limit_fields_to_role()

    def _limit_fields_to_role(self):
        """Keep only the field group the account's role owns.

        The other role's inputs are removed, not hidden: a posted value for a
        field this account cannot own is then ignored instead of stored. Every
        role keeps the barangay.
        """

        role = self.instance.role
        if role != Profile.Role.FARMER:
            self.fields.pop("farm_name", None)
            self.fields.pop("farm_size", None)
        if role != Profile.Role.BUYER:
            self.fields.pop("preferred_market", None)

    def clean_display_name(self):
        return (self.cleaned_data.get("display_name") or "").strip()

    def clean_avatar(self):
        avatar = self.cleaned_data.get("avatar")
        if not avatar or not isinstance(avatar, UploadedFile):
            return avatar
        return scrub_image(avatar)

    def clean_cover(self):
        cover = self.cleaned_data.get("cover")
        if not cover or not isinstance(cover, UploadedFile):
            return cover
        return scrub_image(cover)

    def save(self, commit=True):
        profile = super().save(commit=commit)
        if not commit:
            return profile

        if self.cleaned_data.get("remove_avatar"):
            profile.avatar = ""
            profile.save(update_fields=["avatar", "updated_at"])
        if self.cleaned_data.get("remove_cover"):
            profile.cover = ""
            profile.save(update_fields=["cover", "updated_at"])

        self._delete_replaced(profile.avatar, self._old_avatar)
        self._delete_replaced(profile.cover, self._old_cover)

        # The URL was cached before the upload replaced or cleared the file.
        profile.__dict__.pop("avatar_url", None)
        return profile

    @staticmethod
    def _delete_replaced(field, old_name):
        """Remove the previous file once the new row has committed."""

        if not old_name or old_name == field.name:
            return
        storage = field.storage
        transaction.on_commit(
            lambda name=old_name, storage=storage: storage.delete(name),
            robust=True,
        )


class DeactivateAccountForm(forms.Form):
    """Proof that the person closing the account is its owner.

    A logged-in session is not proof on its own: a borrowed browser would let
    anyone close an account. An account with a password re-enters it; an
    account without one, which is a Google-only signup, types its username,
    because there is no password to ask for.
    """

    password = forms.CharField(required=False, strip=False)
    username = forms.CharField(required=False, max_length=150)

    def __init__(self, *args, user, **kwargs):
        super().__init__(*args, **kwargs)
        self.user = user
        input_class = (
            "mt-1.5 w-full rounded-xl border border-mist bg-paper px-3.5 "
            "py-2.5 text-sm text-ink placeholder:text-mute focus:border-red-400 "
            "focus:outline-none focus:ring-2 focus:ring-red-200"
        )
        if user.has_usable_password():
            self.fields.pop("username")
            self.fields["password"] = forms.CharField(
                label="Your password",
                strip=False,
                widget=forms.PasswordInput(
                    attrs={
                        "class": input_class,
                        "autocomplete": "current-password",
                    }
                ),
            )
        else:
            self.fields.pop("password")
            self.fields["username"] = forms.CharField(
                label="Your username",
                max_length=150,
                widget=forms.TextInput(
                    attrs={"class": input_class, "autocomplete": "off"}
                ),
            )

    def clean(self):
        cleaned = super().clean()
        if self.user.has_usable_password():
            if not self.user.check_password(cleaned.get("password") or ""):
                raise forms.ValidationError("That password is not correct.")
        else:
            typed = (cleaned.get("username") or "").strip().lower()
            if typed != self.user.get_username().lower():
                raise forms.ValidationError(
                    "Type your username exactly to confirm."
                )
        return cleaned


class ResetPasswordForm(AllauthResetPasswordForm):
    """Password reset request with the shared auth page styling."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        field = self.fields.get("email")
        if field is not None:
            field.label = "Email"
            field.widget.attrs.update(
                {
                    "class": "auth-input",
                    "placeholder": "Email Address",
                    "autocomplete": "email",
                }
            )


class ResetPasswordKeyForm(AllauthResetPasswordKeyForm):
    """Set-new-password form (from reset link) with the shared auth page styling.

    A completed reset is also one of the SRS's ways out of a lockout.
    """

    def save(self, request):
        user = super().save(request)
        lockout.clear(self.user)
        return user

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        password_fields = (
            ("password1", "New password", "New password"),
            ("password2", "Confirm new password", "Confirm new password"),
        )
        for name, label, placeholder in password_fields:
            field = self.fields.get(name)
            if field is not None:
                field.label = label
                field.widget.attrs.update(
                    {
                        "class": "auth-input auth-input-password",
                        "placeholder": placeholder,
                        "autocomplete": "new-password",
                    }
                )

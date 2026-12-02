"""The reporter-facing form and the superuser's staff creation form."""

from django import forms

from accounts.models import Profile, User

from .models import Report


class StaffAccountForm(forms.Form):
    """Email and role for a staff account; the password is never chosen here.

    A superuser creates the row with no usable password, and the owner sets
    one through the ordinary reset link, so no credential is typed by anyone
    else or left in a request log.
    """

    email = forms.EmailField(
        max_length=254,
        widget=forms.EmailInput(
            attrs={
                "class": (
                    "w-full rounded-xl border border-mist bg-paper px-3 py-2 "
                    "text-sm text-ink placeholder:text-mute/70"
                ),
                "placeholder": "name@example.com",
                "required": True,
            }
        ),
    )
    role = forms.ChoiceField(
        choices=Profile.Role.choices,
        initial=Profile.Role.BUYER,
        widget=forms.Select(
            attrs={
                "class": (
                    "rounded-xl border border-mist bg-paper px-3 py-2 "
                    "text-sm text-ink"
                )
            }
        ),
    )

    def clean_email(self):
        email = (self.cleaned_data["email"] or "").strip()
        # Case-insensitive, matching the unique constraint on the model: two
        # accounts differing only by case would be the same login.
        if User.objects.filter(email__iexact=email).exists():
            raise forms.ValidationError(
                "An account already uses that email address."
            )
        return email

    def clean_role(self):
        role = self.cleaned_data["role"]
        if role not in Profile.Role.values:
            raise forms.ValidationError("Choose a role.")
        return role


class ReportForm(forms.ModelForm):
    """One message box. The subject is fixed by the page the reporter came from."""

    class Meta:
        model = Report
        fields = ("message",)
        widgets = {
            "message": forms.Textarea(
                attrs={
                    "rows": 5,
                    "maxlength": 2000,
                    "placeholder": "What happened? Include dates and amounts if you can.",
                }
            ),
        }
        labels = {"message": "What happened?"}

    def clean_message(self):
        message = (self.cleaned_data["message"] or "").strip()
        if len(message) < 10:
            raise forms.ValidationError(
                "Add a little more detail so staff can act on it."
            )
        return message[:2000]

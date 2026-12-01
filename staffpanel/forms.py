"""The reporter-facing form; staff settle reports without one."""

from django import forms

from .models import Report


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

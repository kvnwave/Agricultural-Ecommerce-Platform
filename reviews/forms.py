from django import forms

from .models import Review

# The star row is rendered as radio pills, so the label is the whole control.
STAR_CHOICES = [(value, f"{value} \u2605") for value in range(1, 6)]


class ReviewForm(forms.ModelForm):
    rating = forms.ChoiceField(
        choices=STAR_CHOICES,
        label="Rating",
        widget=forms.RadioSelect,
        help_text="1 is a poor deal, 5 is excellent.",
    )

    class Meta:
        model = Review
        fields = ("rating", "body")
        labels = {"body": "What was the deal like? (optional)"}
        widgets = {
            "body": forms.Textarea(
                attrs={
                    "rows": "4",
                    "maxlength": "1000",
                    "placeholder": (
                        "Mention the produce, the meet-up, and how it was "
                        "handled."
                    ),
                    "class": (
                        "mt-1.5 w-full rounded-xl border border-mist bg-paper "
                        "px-3.5 py-2.5 text-sm text-ink placeholder:text-mute "
                        "focus:border-leaf focus:outline-none focus:ring-2 "
                        "focus:ring-leaf/40"
                    ),
                }
            )
        }

    def clean_body(self):
        return (self.cleaned_data.get("body") or "").strip()

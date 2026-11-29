import logging

from django import forms
from django.db import transaction

from config.images import MAX_IMAGE_BYTES, scrub_image as _scrub_image

from .models import Listing, ListingImage

logger = logging.getLogger(__name__)


class MultipleFileInput(forms.FileInput):
    """Allow the browser to submit more than one file for one field."""

    allow_multiple_selected = True


class MultipleImageField(forms.ImageField):
    """ImageField that validates each file returned by ``getlist``."""

    widget = MultipleFileInput

    def clean(self, data, initial=None):
        if not data:
            data = []
        elif not isinstance(data, (list, tuple)):
            data = [data]

        if self.required and not data:
            raise forms.ValidationError(
                self.error_messages["required"],
                code="required",
            )
        # Count and size come first: Pillow must not parse files the request
        # would reject anyway.
        if len(data) > Listing.MAX_IMAGES:
            raise forms.ValidationError(
                f"Add at most {Listing.MAX_IMAGES} photos."
            )
        for item in data:
            if item.size > MAX_IMAGE_BYTES:
                raise forms.ValidationError(
                    "Each photo must be smaller than 5 MB."
                )

        return [super().clean(item, initial=None) for item in data]


class ListingForm(forms.ModelForm):
    images = MultipleImageField(
        required=False,
        widget=MultipleFileInput(attrs={"accept": "image/*"}),
        help_text=f"Add up to {Listing.MAX_IMAGES} photos. The first is the cover.",
    )
    remove_images = forms.ModelMultipleChoiceField(
        queryset=ListingImage.objects.none(),
        required=False,
        widget=forms.CheckboxSelectMultiple,
        label="Remove photos",
    )
    field_order = (
        "title",
        "category",
        "condition",
        "description",
        "price",
        "is_free",
        "unit",
        "stock_quantity",
        "bulk_order",
        "meetup",
        "meetup_location",
        "meetup_notes",
        "direct_to_market",
        "delivery",
        "status",
        "status_note",
        "images",
        "remove_images",
    )

    class Meta:
        model = Listing
        fields = (
            "title",
            "category",
            "condition",
            "description",
            "price",
            "is_free",
            "unit",
            "stock_quantity",
            "bulk_order",
            "meetup",
            "meetup_location",
            "meetup_notes",
            "direct_to_market",
            "delivery",
            "status",
            "status_note",
        )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance.pk:
            self.fields["remove_images"].queryset = self.instance.images.all()
        else:
            self.fields.pop("remove_images")

        # The template renders condition as radio pills instead of a dropdown.
        # Choices live on the widget instance, so pass them to the new one.
        condition = self.fields["condition"]
        condition.widget = forms.RadioSelect(choices=condition.choices)

        field_class = (
            "w-full rounded-xl border border-mist bg-paper px-3.5 py-2.5 "
            "text-sm text-ink placeholder:text-mute focus:border-leaf "
            "focus:outline-none focus:ring-2 focus:ring-leaf/40"
        )
        placeholders = {
            "title": "Listing title",
            "description": "Describe your produce",
            "price": "Price of your listing",
            "meetup_location": "Search location",
            "meetup_notes": "Add notes for the buyer",
            "status_note": "Tell buyers when you expect to restock",
        }
        for name, field in self.fields.items():
            if name in {"images", "condition", "remove_images"}:
                continue
            widget = field.widget
            if isinstance(
                widget, (forms.CheckboxInput, forms.CheckboxSelectMultiple)
            ):
                continue
            if isinstance(widget, forms.Textarea):
                widget.attrs.setdefault("rows", "4")
                # Buyer-facing notes stay compact; the description keeps 4.
                if name == "meetup_notes":
                    widget.attrs["rows"] = "2"
            widget.attrs.setdefault("class", field_class)
            if name == "price":
                widget.attrs["class"] += " pl-9"
                widget.attrs.setdefault("min", "0.01")
                widget.attrs.setdefault("step", "0.01")
            elif name == "meetup_location":
                widget.attrs["class"] += " pr-10"
            elif name == "stock_quantity":
                widget.attrs.setdefault("min", "0")
                widget.attrs.setdefault("step", "0.01")
            if name in placeholders:
                widget.attrs.setdefault("placeholder", placeholders[name])

    def clean_images(self):
        images = self.cleaned_data.get("images") or []
        return [_scrub_image(image) for image in images]

    def clean(self):
        cleaned_data = super().clean()

        # A rejected upload is missing from cleaned_data, so counting here
        # would also add "Add at least one photo." The upload error is the
        # actionable one; do not stack a contradictory second message on it.
        if self.has_error("images"):
            return cleaned_data

        existing = self.instance.images.count() if self.instance.pk else 0
        error = self.photo_total_error(existing)
        if error:
            self.add_error("images", error)

        return cleaned_data

    def _post_clean(self):
        """Drop the model's echo of a field that already failed validation.

        Django excludes an invalid field from *field* validation but still
        runs ``Model.clean()``, and ``add_error`` appends its message to the
        same list. A malformed price would otherwise show "Enter a number."
        followed by "Set a price or mark the listing as free.", which reads
        like two separate problems.
        """

        # Read ``_errors`` rather than ``errors``: the property calls
        # ``full_clean()`` again. Field validation has already run here.
        counts = {
            name: len(errors) for name, errors in self._errors.items()
        }
        super()._post_clean()
        for name, count in counts.items():
            errors = self._errors.get(name)
            if errors is not None and len(errors) > count:
                self._errors[name] = self.error_class(list(errors)[:count])

    def photo_total_error(self, existing):
        """Return the photo-count error for ``existing`` stored photos.

        Called during validation and again under the row lock by the edit
        view, so two concurrent edits cannot both pass the minimum check.
        """

        images = self.cleaned_data.get("images") or []
        removed = self.cleaned_data.get("remove_images")
        remaining = existing - (removed.count() if removed else 0)
        total = remaining + len(images)
        status = self.cleaned_data.get("status")

        if total > Listing.MAX_IMAGES:
            return f"Add at most {Listing.MAX_IMAGES} photos."
        # Drafts may hold incomplete work, including no photo yet. A listing
        # buyers can see must have a cover.
        if total == 0 and status in (
            Listing.Status.ACTIVE,
            Listing.Status.SOLD_OUT,
        ):
            return "Add at least one photo."
        return None

    def save(self, commit=True):
        if not commit:
            # The photo writes below need a saved listing and would be
            # silently skipped, losing the upload. Fail loudly instead.
            raise ValueError(
                "ListingForm.save() must be called with commit=True; "
                "photo creation and removal need the database transaction."
            )

        with transaction.atomic():
            listing = super().save(commit=True)

            removed = self.cleaned_data.get("remove_images")
            if removed:
                removed.delete()

            created_images = []
            try:
                position = max(
                    (image.position for image in listing.images.all()),
                    default=-1,
                ) + 1
                for offset, image in enumerate(
                    self.cleaned_data.get("images") or []
                ):
                    listing_image = ListingImage(
                        listing=listing,
                        image=image,
                        position=position + offset,
                    )
                    # Track before saving: a storage write can succeed while
                    # the row insert fails, and that file still needs cleanup.
                    created_images.append(listing_image)
                    listing_image.save()
            except Exception:
                self._delete_committed_images(created_images)
                raise

        return listing

    @staticmethod
    def _delete_committed_images(images):
        """Best-effort removal of files written before a failed save."""

        for listing_image in images:
            image_file = listing_image.image
            # _committed is only set after upload_to has run and the storage
            # backend has written the file, so this never deletes by the raw
            # upload filename.
            if not image_file or not image_file._committed:
                continue
            try:
                image_file.storage.delete(image_file.name)
            except Exception:
                logger.exception(
                    "Could not remove uploaded listing photo %s",
                    image_file.name,
                )

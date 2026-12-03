import logging
from decimal import Decimal

from django import forms
from django.db import transaction
from django.db.models import Max

from config.images import MAX_IMAGE_BYTES, scrub_image as _scrub_image

from .models import Listing, ListingImage, PublicMarket, SavedSearch

logger = logging.getLogger(__name__)

PHOTO_REQUIRED_STATUSES = (Listing.Status.ACTIVE, Listing.Status.SOLD_OUT)


def photo_total_error(existing_count, cleaned_data, status):
    """Return the photo-count error for a form or a locked re-check.

    One rule shared by validation, the edit view's recount under the row lock,
    and ``ListingForm.clean``.
    """

    removed = cleaned_data.get("remove_images") or []
    removed_count = len(removed)
    new_count = len(cleaned_data.get("images") or [])
    total = existing_count - removed_count + new_count
    if total == 0 and status in PHOTO_REQUIRED_STATUSES:
        return "Add at least one photo."
    if total > Listing.MAX_IMAGES:
        return f"Add at most {Listing.MAX_IMAGES} photos."
    return None


FIELD_CLASS = "mt-1 w-full rounded-xl border border-mist bg-white px-3 py-2 text-sm text-ink"


class SavedSearchForm(forms.ModelForm):
    """Create an alert from a filter set.

    Validation lives on the model too, so an admin or a script cannot store a
    search that matches everything or a reversed price range.
    """

    class Meta:
        model = SavedSearch
        fields = [
            "query",
            "category",
            "condition",
            "pricing",
            "location",
            "min_price",
            "max_price",
        ]
        labels = {
            "query": "Words",
            "min_price": "Lowest price (₱)",
            "max_price": "Highest price (₱)",
        }
        widgets = {
            "query": forms.TextInput(
                attrs={"class": FIELD_CLASS, "placeholder": "e.g. ripe tomatoes"}
            ),
            "category": forms.Select(attrs={"class": FIELD_CLASS}),
            "condition": forms.Select(attrs={"class": FIELD_CLASS}),
            "pricing": forms.Select(attrs={"class": FIELD_CLASS}),
            "location": forms.TextInput(
                attrs={"class": FIELD_CLASS, "placeholder": "e.g. Quezon City"}
            ),
            "min_price": forms.NumberInput(
                attrs={"class": FIELD_CLASS, "min": "0", "step": "0.01"}
            ),
            "max_price": forms.NumberInput(
                attrs={"class": FIELD_CLASS, "min": "0", "step": "0.01"}
            ),
        }

    def clean(self):
        cleaned = super().clean()
        filters = (
            cleaned.get("query"),
            cleaned.get("category"),
            cleaned.get("condition"),
            cleaned.get("pricing"),
            cleaned.get("location"),
        )
        if (
            not any(filters)
            and cleaned.get("min_price") is None
            and cleaned.get("max_price") is None
        ):
            raise forms.ValidationError("Choose at least one filter to save.")
        min_price = cleaned.get("min_price")
        max_price = cleaned.get("max_price")
        if (
            min_price is not None
            and max_price is not None
            and min_price > max_price
        ):
            self.add_error(
                "max_price", "Maximum price cannot be below the minimum."
            )
        return cleaned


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
        help_text=(
            f"Add up to {Listing.MAX_IMAGES} photos. The earliest photo still "
            "on the listing is the cover."
        ),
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
        "available_on",
        "bulk_order",
        "meetup_location",
        "meetup_notes",
        "direct_to_market",
        "markets",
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
            "available_on",
            "bulk_order",
            "meetup_location",
            "meetup_notes",
            "direct_to_market",
            "markets",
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

        # For Sale / For Free is one choice between two states, not a single
        # checkbox with two labels. As a checkbox, clicking the selected
        # "For Sale" label toggled the field and silently made the listing
        # free. The two radios keep the field name and the "on" value, so the
        # POST contract and the free/paid database rule are unchanged.
        self.fields["is_free"].widget = forms.RadioSelect(
            choices=[(False, "For Sale"), (True, "For Free")]
        )

        # "Available from" is a day to pick, not a string to type, so the
        # browser's own calendar opens on it. The value it writes is ISO, which
        # is what the field validates and what every stored row holds.
        self.fields["available_on"].widget = forms.DateInput(
            attrs={"type": "date"}, format="%Y-%m-%d"
        )

        # The idle sweep owns expiry, so the form never offers it. An expired
        # row opens as active: a successful save puts it back on the market.
        self.fields["status"].choices = [
            choice
            for choice in Listing.Status.choices
            if choice[0] != Listing.Status.EXPIRED
        ]
        if self.instance.pk and self.instance.status == Listing.Status.EXPIRED:
            self.initial["status"] = Listing.Status.ACTIVE

        # The model column predates the rule, so it is blank at the database
        # level to keep legacy rows valid; every form submission must fill it.
        location = self.fields["meetup_location"]
        location.required = True
        location.label = "Location"
        location.help_text = "Barangay or city where buyers can get the produce."
        self.fields["meetup_notes"].label = "Notes for the buyer"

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
            if isinstance(widget, forms.Select) and not isinstance(
                widget, forms.RadioSelect
            ):
                # One branded picker, on the listing form as everywhere else.
                widget.attrs["class"] += " form-select"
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

    @property
    def selected_market_ids(self):
        """Market pks to keep checked: the POSTed ones, else the stored ones.

        ``ModelForm`` does not copy a many-to-many selection onto the instance,
        so a rejected POST would otherwise re-render the saved rows and lose
        what the farmer had just ticked.
        """

        if self.is_bound:
            # A real request binds a QueryDict, which keeps every checkbox;
            # a plain dict (tests, direct construction) holds one value or a
            # list, and neither has getlist.
            if hasattr(self.data, "getlist"):
                values = self.data.getlist("markets")
            else:
                value = self.data.get("markets")
                if isinstance(value, (list, tuple)):
                    values = value
                else:
                    values = [value] if value not in (None, "") else []
            return [str(value) for value in values if str(value).isdigit()]
        if self.instance.pk:
            return [
                str(pk)
                for pk in self.instance.markets.values_list("pk", flat=True)
            ]
        return []

    @property
    def selected_markets(self):
        """The markets to render as already-checked rows."""

        ids = self.selected_market_ids
        if not ids:
            return []
        return list(PublicMarket.objects.filter(pk__in=ids).order_by("name"))

    def clean_images(self):
        images = self.cleaned_data.get("images") or []
        return [_scrub_image(image) for image in images]

    def clean(self):
        cleaned_data = super().clean()

        # A listing that goes direct to market names at least one market: a
        # retailer reading it needs to know where the produce is. Turning the
        # toggle off drops every market the POST still carries; save_m2m then
        # clears the join rows.
        if cleaned_data.get("direct_to_market"):
            if not cleaned_data.get("markets"):
                self.add_error(
                    "markets",
                    "Pick at least one market or turn off Direct to market.",
                )
        else:
            cleaned_data["markets"] = []

        # A rejected upload is missing from cleaned_data, so counting here
        # would also add "Add at least one photo." The upload error is the
        # actionable one; do not stack a contradictory second message on it.
        if self.has_error("images"):
            return cleaned_data

        existing = self.instance.images.count() if self.instance.pk else 0
        error = photo_total_error(
            existing,
            cleaned_data,
            cleaned_data.get("status") or self.instance.status,
        )
        if error:
            self.add_error("images", error)

        return cleaned_data

    def _post_clean(self):
        # A malformed price is already reported on the field. Model.full_clean
        # would add "Set a price or mark the listing as free." on top of it,
        # because the invalid value never reaches cleaned_data. Satisfy the
        # model rule for the duration of validation; the field error stands.
        if "price" in self.errors and not self.instance.is_free:
            self.instance.price = Decimal("0.01")
        super()._post_clean()

    def save(self, commit=True):
        # Photos, removals, and the listing itself are written together.
        # Silently returning an unsaved instance would drop them without an
        # error, so fail loudly instead.
        if not commit:
            raise ValueError(
                "ListingForm.save(commit=False) is not supported; "
                "call save() so photos and removals are applied."
            )

        with transaction.atomic():
            listing = super().save(commit=True)

            removed = self.cleaned_data.get("remove_images")
            if removed:
                removed.delete()

            created_images = []
            try:
                # One aggregate, not every stored photo loaded to read a
                # single position number.
                highest = listing.images.aggregate(
                    highest=Max("position")
                )["highest"]
                position = 0 if highest is None else highest + 1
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
            files = [image_file]
            if listing_image.thumbnail:
                files.append(listing_image.thumbnail)
            for stored in files:
                if not stored._committed:
                    continue
                try:
                    stored.storage.delete(stored.name)
                except Exception:
                    logger.exception(
                        "Could not remove uploaded listing photo %s",
                        stored.name,
                    )

import io
from pathlib import Path

from django import forms
from django.core.files.base import ContentFile
from PIL import Image, ImageOps, UnidentifiedImageError

# Only formats the marketplace re-encodes cleanly. Rejecting the rest keeps
# stored files free of EXIF and other embedded metadata.
IMAGE_FORMATS = {"JPEG", "PNG", "WEBP"}
IMAGE_SUFFIXES = {"JPEG": ".jpg", "PNG": ".png", "WEBP": ".webp"}
MAX_IMAGE_BYTES = 5 * 1024 * 1024
# Cards render the cover at a few hundred pixels wide. Building that copy at
# upload keeps a 5 MB original off the browse page; the detail page still
# serves the full photo.
THUMBNAIL_SIZE = (400, 400)


def scrub_image(upload):
    """Re-encode an upload so EXIF, GPS, and other metadata are dropped."""

    if upload.size > MAX_IMAGE_BYTES:
        raise forms.ValidationError("Each photo must be smaller than 5 MB.")

    if hasattr(upload, "seek"):
        upload.seek(0)

    output = io.BytesIO()
    try:
        with Image.open(upload) as source:
            image_format = source.format
            if image_format not in IMAGE_FORMATS:
                raise forms.ValidationError(
                    "Upload a JPEG, PNG, or WebP photo."
                )
            max_pixels = Image.MAX_IMAGE_PIXELS
            if (
                max_pixels is not None
                and source.width * source.height > max_pixels
            ):
                raise forms.ValidationError(
                    "This photo is too large to process. "
                    f"Use an image under {max_pixels // 1_000_000} megapixels."
                )

            transposed = ImageOps.exif_transpose(source)
            try:
                if image_format == "JPEG":
                    converted = transposed.convert("RGB")
                elif image_format == "PNG":
                    if transposed.mode not in ("RGB", "RGBA", "L", "LA", "P"):
                        converted = transposed.convert("RGBA")
                    else:
                        converted = transposed
                elif transposed.mode not in ("RGB", "RGBA"):
                    converted = transposed.convert("RGBA")
                else:
                    converted = transposed

                try:
                    options = {"optimize": True}
                    if image_format in {"JPEG", "WEBP"}:
                        options["quality"] = 90
                    converted.save(output, format=image_format, **options)
                finally:
                    if converted is not transposed:
                        converted.close()
            finally:
                if transposed is not source:
                    transposed.close()
    except forms.ValidationError:
        raise
    except (
        Image.DecompressionBombError,
        UnidentifiedImageError,
        OSError,
        ValueError,
    ) as exc:
        raise forms.ValidationError(
            "Upload a valid JPEG, PNG, or WebP photo."
        ) from exc

    data = output.getvalue()
    if len(data) > MAX_IMAGE_BYTES:
        raise forms.ValidationError("Each photo must be smaller than 5 MB.")
    stem = Path(upload.name).stem or "photo"
    return ContentFile(data, name=f"{stem}{IMAGE_SUFFIXES[image_format]}")


def make_thumbnail(data):
    """Build the card-sized copy of an already-scrubbed photo.

    Takes bytes rather than a file so the caller keeps its own upload or
    stored object untouched. The format matches the source, so a JPEG stays
    a JPEG and a transparent PNG keeps its alpha channel.
    """

    with Image.open(io.BytesIO(data)) as source:
        image_format = (
            source.format if source.format in IMAGE_FORMATS else "JPEG"
        )
        transposed = ImageOps.exif_transpose(source)
        try:
            thumb = transposed.copy()
        finally:
            if transposed is not source:
                transposed.close()

    thumb.thumbnail(THUMBNAIL_SIZE, Image.LANCZOS)
    if image_format == "JPEG":
        thumb = thumb.convert("RGB")
    elif thumb.mode not in {"RGB", "RGBA"}:
        thumb = thumb.convert("RGBA")

    output = io.BytesIO()
    options = {"optimize": True}
    if image_format in {"JPEG", "WEBP"}:
        options["quality"] = 80
    thumb.save(output, format=image_format, **options)
    thumb.close()
    return ContentFile(
        output.getvalue(),
        name=f"thumb{IMAGE_SUFFIXES[image_format]}",
    )

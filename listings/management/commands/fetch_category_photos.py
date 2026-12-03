"""Give each parent category the photograph shown on the category index.

The index draws a real picture of the produce beside each parent row. The
pictures come from the same place the demo listings get theirs: the lead image
of the produce's Wikipedia article, which is a photograph of *that* subject,
on Wikimedia Commons under a free licence, with its author, licence and file
page recorded.

The bytes go through whichever storage backend is configured, so a clone
without Supabase keys writes to ``media/`` and a configured environment
uploads to the bucket. No page render fetches anything.

Run it once after the taxonomy is seeded:

    python manage.py fetch_category_photos

A category that already has a photo is left alone unless ``--overwrite`` is
passed, so a picture replaced by hand in the admin survives a re-run.
"""

import json
import time
from io import BytesIO
from pathlib import Path

from django.core.files.base import ContentFile
from django.core.management.base import BaseCommand
from PIL import Image, ImageOps

from listings.demo_photos import subject_photo
from listings.models import Category

CREDITS_PATH = (
    Path(__file__).resolve().parents[2] / "data" / "category_photo_credits.json"
)
# The tile renders at 48px; 256 keeps it crisp on a high-density screen and
# still costs a few kilobytes.
ICON_SIZE = 256
ICON_QUALITY = 82
# Commons answers a burst of requests with 429 and ``subject_photo`` reads that
# as "no photo", so one request a second keeps a full run inside the limit.
COMMONS_PAUSE = 1.0

# The Wikipedia article whose lead photograph stands for the category. A
# parent without an entry is reported and left without a photo, which the
# index draws as a monogram.
ARTICLES = {
    "vegetables": "Vegetable",
    "fruits": "Fruit",
    "root-crops-and-tubers": "Root vegetable",
    "grains-and-cereals": "Cereal",
    "legumes-and-beans": "Legume",
    "nuts-and-seeds": "Mixed nuts",
    "herbs-and-spices": "Herb",
    "mushrooms": "Edible mushroom",
    "meat": "Meat",
    "poultry": "Chicken",
    "eggs": "Egg carton",
    "fish": "Tilapia",
    "shellfish-and-crustaceans": "Shellfish",
    "dried-and-processed-seafood": "Dried shrimp",
    "animal-feed": "Hay",
    "seeds-and-planting-material": "Seed",
    "farm-inputs": "Compost",
    "processed-farm-products": "Copra",
    "honey-and-bee-products": "Honey",
}


def square_icon(data):
    """Return JPEG bytes for a square crop of ``data`` at the tile size."""

    with Image.open(BytesIO(data)) as source:
        cropped = ImageOps.fit(
            ImageOps.exif_transpose(source).convert("RGB"),
            (ICON_SIZE, ICON_SIZE),
            Image.LANCZOS,
        )
    output = BytesIO()
    cropped.save(output, format="JPEG", quality=ICON_QUALITY, optimize=True)
    cropped.close()
    return output.getvalue()


def load_credits():
    """The attribution already recorded for the seeded photographs."""

    if not CREDITS_PATH.exists():
        return {}
    try:
        return json.loads(CREDITS_PATH.read_text())
    except (OSError, ValueError):
        return {}


def save_credits(entries):
    """Write the attribution file the seeded photographs are documented by."""

    CREDITS_PATH.parent.mkdir(parents=True, exist_ok=True)
    CREDITS_PATH.write_text(json.dumps(entries, indent=1, sort_keys=True) + "\n")
    return CREDITS_PATH


class Command(BaseCommand):
    help = (
        "Fetch a real photograph for each parent category from Wikimedia "
        "Commons."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--overwrite",
            action="store_true",
            help="Replace a category that already has a photograph.",
        )
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Report what would be fetched without writing anything.",
        )

    def handle(self, *args, **options):
        credits = load_credits()
        fetched = skipped = 0
        missing = []

        parents = Category.objects.filter(parent__isnull=True).order_by("name")
        for category in parents:
            if category.icon and not options["overwrite"]:
                skipped += 1
                continue

            article = ARTICLES.get(category.slug)
            if not article:
                missing.append(f"{category.slug}: no article mapped")
                continue

            time.sleep(COMMONS_PAUSE)
            photo = subject_photo(article)
            if not photo:
                missing.append(
                    f"{category.slug}: no usable photo on {article!r}"
                )
                continue

            data, credit = photo
            if options["dry_run"]:
                self.stdout.write(
                    f"would fetch {category.slug} from {article}"
                )
                continue

            previous = category.icon.name if category.icon else ""
            category.icon.save(
                f"{category.slug}.jpg",
                ContentFile(square_icon(data)),
                save=False,
            )
            category.save(update_fields=["icon"])
            # An overwrite leaves the old object behind otherwise, and the
            # bucket is not the place to collect orphans.
            if previous and previous != category.icon.name:
                category.icon.storage.delete(previous)

            credits[category.slug] = credit
            fetched += 1
            self.stdout.write(
                f"{category.slug}: {credit['file']} ({credit['licence']})"
            )

        if fetched:
            save_credits(credits)

        for line in missing:
            self.stderr.write(f"skipped {line}")
        self.stdout.write(
            self.style.SUCCESS(
                f"{fetched} photographed, {skipped} already set, "
                f"{len(missing)} without a photo"
            )
        )

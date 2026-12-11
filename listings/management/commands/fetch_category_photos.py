"""Give each category the photograph shown on the category pages.

The category index draws a real picture of the produce beside every row, and
the category page's sideways strip draws one per subcategory tile. The
pictures come from the same place the demo listings get theirs: the lead image
of the produce's Wikipedia article, which is a photograph of *that* subject,
on Wikimedia Commons under a free licence, with its author, licence and file
page recorded.

A parent category names its article in ``ARTICLES``. A subcategory's article is
looked up from its name, and the hit is accepted only when its title starts
with that name, so a search for "pollard" cannot land on an unrelated page.

The bytes go through whichever storage backend is configured, so a clone
without Supabase keys writes to ``media/`` and a configured environment
uploads to the bucket. No page render fetches anything.

Run it once after the taxonomy is seeded:

    python manage.py fetch_category_photos

A category that already has a photo is left alone unless ``--overwrite`` is
passed, so a picture replaced by hand in the admin survives a re-run.
``--parents-only`` keeps the scope of the first run, which photographed the 19
parents and left the subcategories to their dot.
"""

import json
import time
from io import BytesIO
from pathlib import Path

from django.core.files.base import ContentFile
from django.core.management.base import BaseCommand
from PIL import Image, ImageOps

from listings.demo_photos import find_article, subject_photo
from listings.models import Category

CREDITS_PATH = (
    Path(__file__).resolve().parents[2] / "data" / "category_photo_credits.json"
)
# The index tile renders at 48px and the strip tile at 92px; 256 keeps both
# crisp on a high-density screen and still costs a few kilobytes.
ICON_SIZE = 256
ICON_QUALITY = 82
# Wikimedia answers a burst of requests with 429, so a full run leaves room
# between categories; `demo_photos` also retries a refusal with backoff.
# One and a half seconds kept a 271-category run under the limit.
COMMONS_PAUSE = 1.5

# The Wikipedia article whose lead photograph stands for the parent category.
# A parent without an entry falls back to its own name, which is what the 19
# seeded parents also resolve to.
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


def clean_name(name):
    """Drop a trailing gloss in brackets: "Copra Meal (Sapal ng Niyog)".

    The taxonomy carries the Filipino name in brackets for the reader. A
    Wikipedia lookup must not, because no article is titled that way.
    """

    stripped = name.split("(", 1)[0].strip()
    return stripped or name.strip()


def article_for(category):
    """The Wikipedia article that stands for ``category``, or ``""``."""

    explicit = ARTICLES.get(category.slug)
    if explicit:
        return explicit
    return find_article(clean_name(category.name))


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
        "Fetch a real photograph for each category from Wikimedia Commons."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--overwrite",
            action="store_true",
            help="Replace a category that already has a photograph.",
        )
        parser.add_argument(
            "--parents-only",
            action="store_true",
            help="Photograph the parent categories only, as the first run did.",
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

        categories = Category.objects.order_by("name")
        if options["parents_only"]:
            categories = categories.filter(parent__isnull=True)

        for category in categories:
            if category.icon and not options["overwrite"]:
                skipped += 1
                continue

            article = article_for(category)
            if not article:
                missing.append(f"{category.slug}: no article for {category.name!r}")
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

            # The object name is recorded too, so `restore_category_photos`
            # can point another database at the same picture without a
            # second download.
            credits[category.slug] = {**credit, "stored": category.icon.name}
            fetched += 1
            self.stdout.write(
                f"{category.slug}: {credit['file']} ({credit['licence']})"
            )
            # A run over 250 categories must not lose the record it has
            # collected so far if the network drops halfway.
            save_credits(credits)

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

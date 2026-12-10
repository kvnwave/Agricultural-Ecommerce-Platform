"""Put the seeded category photographs back on a database that lacks them.

`fetch_category_photos` downloads each picture and writes the stored object
name to the ``Category.icon`` column. A database that never ran it — a fresh
deployment pointed at its own database, for example — has an empty ``icon`` on
every category, so the index draws a monogram even though the objects already
sit in the bucket.

This command copies the recorded name back into the column. It reads
``listings/data/category_photo_credits.json``, which `fetch_category_photos`
writes and the repository keeps, and it checks that the object is really in
storage before it points a row at it. Nothing is downloaded.

    python manage.py restore_category_photos --dry-run
    python manage.py restore_category_photos

It only fills an empty ``icon``, for a parent or a subcategory. A category that
already has a photograph is left alone, so one replaced by hand in the admin
survives a run.
"""

from django.core.management.base import BaseCommand

from listings.management.commands import fetch_category_photos
from listings.models import Category


class Command(BaseCommand):
    help = "Restore the recorded category photograph names without downloading."

    def add_arguments(self, parser):
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Report what would be restored without writing anything.",
        )

    def handle(self, *args, **options):
        credits = fetch_category_photos.load_credits()
        restored = skipped = 0
        missing = []

        for category in Category.objects.order_by("name"):
            if category.icon:
                skipped += 1
                continue

            entry = credits.get(category.slug) or {}
            name = str(entry.get("stored") or "").strip()
            if not name:
                missing.append(f"{category.slug}: no recorded photograph")
                continue
            # A row that names an object storage does not hold would render a
            # broken image, which is worse than the monogram.
            if not category.icon.storage.exists(name):
                missing.append(f"{category.slug}: {name} is not in storage")
                continue

            if options["dry_run"]:
                self.stdout.write(f"would restore {category.slug} from {name}")
                continue

            category.icon.name = name
            category.save(update_fields=["icon"])
            restored += 1
            self.stdout.write(f"{category.slug}: {name}")

        for line in missing:
            self.stderr.write(f"skipped {line}")
        self.stdout.write(
            self.style.SUCCESS(
                f"{restored} restored, {skipped} already set, "
                f"{len(missing)} without a usable photograph"
            )
        )

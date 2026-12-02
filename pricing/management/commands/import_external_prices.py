import csv
from decimal import Decimal, InvalidOperation
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError
from django.utils.dateparse import parse_date

from listings.models import Category, Listing
from pricing.models import ExternalPrice

# The department's file names its produce the way the wet market signs do,
# so the category is matched by name; a mismatch is reported, never guessed.
HEADINGS = ("category", "unit", "date", "price")


class Command(BaseCommand):
    help = "Import an outside price file with category, unit, date and price."

    def add_arguments(self, parser):
        parser.add_argument("path", help="CSV file to import.")
        parser.add_argument(
            "--source",
            default="Department of Agriculture",
            help="Who published the file; stored on every row.",
        )

    def handle(self, *args, **options):
        path = Path(options["path"])
        if not path.is_file():
            raise CommandError(f"{path} is not a file.")
        source = (options["source"] or "").strip()
        if not source:
            raise CommandError("Name the publisher with --source.")

        imported = 0
        corrected = 0
        with path.open(newline="", encoding="utf-8-sig") as handle:
            reader = csv.DictReader(handle)
            missing = [name for name in HEADINGS if name not in (reader.fieldnames or [])]
            if missing:
                raise CommandError(
                    "The file is missing: %s." % ", ".join(missing)
                )

            for number, row in enumerate(reader, start=2):
                category_name = (row.get("category") or "").strip()
                unit = (row.get("unit") or "").strip()
                price_date = parse_date((row.get("date") or "").strip())
                try:
                    price = Decimal((row.get("price") or "").strip())
                except (InvalidOperation, ValueError):
                    price = None

                if (
                    not category_name
                    or price_date is None
                    or price is None
                    or not price.is_finite()
                    or price <= 0
                    or unit not in Listing.Unit.values
                ):
                    self.stderr.write(
                        f"Line {number}: incomplete category, unit, date or "
                        "price; skipped."
                    )
                    continue

                category = Category.objects.filter(
                    name__iexact=category_name
                ).first()
                if category is None:
                    self.stderr.write(
                        f"Line {number}: “{category_name}” is not a "
                        "category; skipped."
                    )
                    continue

                _, created = ExternalPrice.objects.update_or_create(
                    source=source,
                    category=category,
                    unit=unit,
                    price_date=price_date,
                    defaults={"price": price},
                )
                if created:
                    imported += 1
                else:
                    corrected += 1

        self.stdout.write(
            f"{imported} imported and {corrected} corrected from “{source}”."
        )

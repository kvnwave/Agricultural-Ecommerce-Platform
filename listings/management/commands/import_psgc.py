"""Load the committed PSGC place list into ``PhilippinePlace``.

The data file is ``listings/data/psgc_places.csv.gz``: PSA PSGC 3Q 2026
regions, provinces, cities/municipalities, and barangays, generated from the
CC-BY-4.0 mirror ``open-admin-data/philippines-administrative-divisions``.
The file is small enough to commit but far too large for a data migration, so
it is loaded by this command, which is safe to run again after an update.
"""

import csv
import gzip
from decimal import Decimal, InvalidOperation
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from listings.models import PhilippinePlace
from listings.search import compact, normalize

CHUNK_SIZE = 2000


def default_data_path():
    return Path(settings.BASE_DIR) / "listings" / "data" / "psgc_places.csv.gz"


def parse_decimal(value):
    if not value:
        return None
    try:
        return Decimal(value)
    except InvalidOperation:
        return None


class Command(BaseCommand):
    help = "Import the PSA PSGC place list used for listing location suggestions."

    def add_arguments(self, parser):
        parser.add_argument(
            "--path",
            default=None,
            help="CSV or CSV.GZ file to import (defaults to listings/data/psgc_places.csv.gz).",
        )

    def handle(self, *args, **options):
        path = Path(options["path"]) if options["path"] else default_data_path()
        if not path.exists():
            raise CommandError(f"PSGC data file not found: {path}")

        rows = list(self.read_rows(path))
        if not rows:
            raise CommandError(f"PSGC data file has no place rows: {path}")

        before = PhilippinePlace.objects.count()
        with transaction.atomic():
            for start in range(0, len(rows), CHUNK_SIZE):
                PhilippinePlace.objects.bulk_create(
                    rows[start : start + CHUNK_SIZE],
                    update_conflicts=True,
                    unique_fields=["psgc_code"],
                    update_fields=[
                        "name",
                        "name_normalized",
                        "name_compact",
                        "search_compact",
                        "level",
                        "city_name",
                        "province_name",
                        "region_name",
                        "latitude",
                        "longitude",
                        "zip_code",
                    ],
                )
        after = PhilippinePlace.objects.count()
        created = max(after - before, 0)

        self.stdout.write(
            self.style.SUCCESS(
                f"Imported {len(rows)} PSGC places "
                f"({created} new, {len(rows) - created} updated)."
            )
        )

    def read_rows(self, path):
        """Yield unsaved instances, skipping the provenance comment lines."""

        opener = gzip.open if path.suffix == ".gz" else open
        with opener(path, "rt", encoding="utf-8", newline="") as handle:
            lines = (line for line in handle if not line.startswith("#"))
            reader = csv.DictReader(lines)
            for record in reader:
                name = (record.get("name") or "").strip()
                if not name:
                    continue
                city_name = (record.get("city_name") or "").strip()
                province_name = (record.get("province_name") or "").strip()
                region_name = (record.get("region_name") or "").strip()
                yield PhilippinePlace(
                    psgc_code=(record.get("psgc_code") or "").strip(),
                    name=name,
                    name_normalized=normalize(name),
                    name_compact=compact(name),
                    search_compact=compact(
                        " ".join(
                            part
                            for part in (
                                city_name,
                                province_name,
                                region_name,
                                name,
                            )
                            if part
                        )
                    ),
                    level=(record.get("level") or "").strip(),
                    city_name=city_name,
                    province_name=province_name,
                    region_name=region_name,
                    latitude=parse_decimal(record.get("latitude")),
                    longitude=parse_decimal(record.get("longitude")),
                    zip_code=(record.get("zip_code") or "").strip(),
                )

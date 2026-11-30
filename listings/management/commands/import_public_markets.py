"""Load the OpenStreetMap public-market snapshot into ``PublicMarket``.

The data file is ``listings/data/public_markets.csv.gz``: every
``amenity=marketplace`` element inside the Philippines, taken from the Overpass
API and reduced to name, OSM element, coordinates, and the city/province tags.
The file is small enough to commit, and loading it keeps the listing form's
"Direct to market" lookup off the network: one Overpass query used to take
around 30 seconds.

``--fetch`` refreshes the snapshot from Overpass before importing. That is a
maintainer action, never a deploy or request step, so it prints progress and
gives the upstream a long timeout. ``--save`` writes the fetched rows back to
the default CSV path so the committed snapshot can be refreshed deliberately.

Data (c) OpenStreetMap contributors, available under the ODbL.
"""

import csv
import gzip
import json
from decimal import Decimal, InvalidOperation
from pathlib import Path

import requests
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from listings.models import PublicMarket

CHUNK_SIZE = 2000
OVERPASS_URL = "https://overpass-api.de/api/interpreter"
# Overpass rejects the default urllib/curl agent with a 406 from nginx, and
# answers a misleading HTML error without the JSON accept header.
USER_AGENT = "agri-marketplace-import/1.0 (listing form public markets)"
FETCH_TIMEOUT = 420
QUERY = (
    "[out:json][timeout:{timeout}];"
    'area["ISO3166-1"="PH"][admin_level=2]->.ph;'
    '(node["amenity"="marketplace"](area.ph);'
    'way["amenity"="marketplace"](area.ph);'
    'relation["amenity"="marketplace"](area.ph););'
    "out center;"
)
PROVENANCE = [
    "# Public markets from OpenStreetMap, queried through the Overpass API.",
    "# amenity=marketplace inside the Philippines (ISO3166-1=PH).",
    "# Data (c) OpenStreetMap contributors, available under the ODbL.",
    "# Refresh with: python manage.py import_public_markets --fetch --save",
]
FIELDNAMES = [
    "name",
    "osm_type",
    "osm_id",
    "latitude",
    "longitude",
    "city_name",
    "province_name",
]
COLUMNS = [
    "name",
    "osm_type",
    "osm_id",
    "latitude",
    "longitude",
    "city_name",
    "province_name",
]
NAME_MAX_LENGTH = PublicMarket._meta.get_field("name").max_length
TAG_MAX_LENGTH = PublicMarket._meta.get_field("city_name").max_length


def default_data_path():
    return (
        Path(settings.BASE_DIR)
        / "listings"
        / "data"
        / "public_markets.csv.gz"
    )


def parse_decimal(value):
    if value in (None, ""):
        return None
    try:
        return Decimal(str(value))
    except InvalidOperation:
        return None


def element_to_row(element):
    """Reduce one Overpass element to a CSV record, or ``None`` to skip it.

    Ways and relations carry their position in ``center``; nodes carry
    top-level ``lat``/``lon``. Reading only the top-level pair is what made the
    old browser code show ``NaN km`` for most markets.
    """

    tags = element.get("tags") or {}
    name = " ".join((tags.get("name") or "").split())[:NAME_MAX_LENGTH]
    if not name:
        return None

    latitude = parse_decimal(element.get("lat"))
    longitude = parse_decimal(element.get("lon"))
    if latitude is None or longitude is None:
        center = element.get("center") or {}
        latitude = parse_decimal(center.get("lat"))
        longitude = parse_decimal(center.get("lon"))
    if latitude is None or longitude is None:
        return None

    osm_id = element.get("id")
    osm_type = element.get("type")
    if not isinstance(osm_id, int) or osm_type not in PublicMarket.OsmType.values:
        return None

    city_name = " ".join(
        (tags.get("addr:city") or tags.get("addr:municipality") or "").split()
    )[:TAG_MAX_LENGTH]
    province_name = " ".join(
        (tags.get("addr:province") or tags.get("addr:state") or "").split()
    )[:TAG_MAX_LENGTH]

    return {
        "name": name,
        "osm_type": osm_type,
        "osm_id": osm_id,
        "latitude": latitude,
        "longitude": longitude,
        "city_name": city_name,
        "province_name": province_name,
    }


class Command(BaseCommand):
    help = "Import the OpenStreetMap public markets used by 'Direct to market'."

    def add_arguments(self, parser):
        parser.add_argument(
            "--path",
            default=None,
            help=(
                "CSV or CSV.GZ file to import "
                "(defaults to listings/data/public_markets.csv.gz)."
            ),
        )
        parser.add_argument(
            "--fetch",
            action="store_true",
            help="Query Overpass for a fresh snapshot instead of reading the file.",
        )
        parser.add_argument(
            "--save",
            action="store_true",
            help="With --fetch, write the fetched rows to the default snapshot path.",
        )

    def handle(self, *args, **options):
        path = Path(options["path"]) if options["path"] else default_data_path()

        if options["fetch"]:
            rows = self.fetch_rows()
            if options["save"]:
                target = path if options["path"] else default_data_path()
                self.write_rows(target, rows)
                self.stdout.write(f"Wrote {len(rows)} markets to {target}")
        else:
            if not path.exists():
                raise CommandError(f"Public market data file not found: {path}")
            rows = list(self.read_rows(path))

        if not rows:
            raise CommandError("The public market snapshot has no usable rows.")

        before = PublicMarket.objects.count()
        with transaction.atomic():
            for start in range(0, len(rows), CHUNK_SIZE):
                PublicMarket.objects.bulk_create(
                    [
                        PublicMarket(
                            name=row["name"],
                            osm_type=row["osm_type"],
                            osm_id=row["osm_id"],
                            latitude=row["latitude"],
                            longitude=row["longitude"],
                            city_name=row["city_name"],
                            province_name=row["province_name"],
                        )
                        for row in rows[start : start + CHUNK_SIZE]
                    ],
                    update_conflicts=True,
                    unique_fields=["osm_type", "osm_id"],
                    update_fields=[
                        "name",
                        "latitude",
                        "longitude",
                        "city_name",
                        "province_name",
                    ],
                )
        after = PublicMarket.objects.count()
        created = max(after - before, 0)

        self.stdout.write(
            self.style.SUCCESS(
                f"Imported {len(rows)} public markets "
                f"({created} new, {len(rows) - created} updated)."
            )
        )

    def fetch_rows(self):
        """Ask Overpass for the country's markets and keep the usable ones."""

        self.stdout.write("Querying Overpass for Philippines public markets…")
        try:
            response = requests.post(
                OVERPASS_URL,
                data={"data": QUERY.format(timeout=FETCH_TIMEOUT - 60)},
                headers={
                    "User-Agent": USER_AGENT,
                    "Accept": "application/json",
                },
                timeout=FETCH_TIMEOUT,
            )
        except requests.RequestException as error:
            raise CommandError(f"Overpass request failed: {error}") from error

        if response.status_code != 200:
            raise CommandError(
                f"Overpass answered {response.status_code} for the market query."
            )
        try:
            payload = response.json()
        except ValueError as error:
            raise CommandError("Overpass did not return JSON.") from error

        elements = payload.get("elements") or []
        rows = [
            row
            for row in (element_to_row(element) for element in elements)
            if row is not None
        ]
        skipped = len(elements) - len(rows)
        self.stdout.write(
            f"Overpass returned {len(elements)} elements "
            f"({len(rows)} usable, {skipped} unnamed or without a position)."
        )
        return rows

    def read_rows(self, path):
        """Yield market records from a committed snapshot, skipping comments."""

        opener = gzip.open if path.suffix == ".gz" else open
        with opener(path, "rt", encoding="utf-8", newline="") as handle:
            lines = (line for line in handle if not line.startswith("#"))
            reader = csv.DictReader(lines)
            for record in reader:
                name = " ".join((record.get("name") or "").split())[
                    :NAME_MAX_LENGTH
                ]
                latitude = parse_decimal(record.get("latitude"))
                longitude = parse_decimal(record.get("longitude"))
                if not name or latitude is None or longitude is None:
                    continue
                yield {
                    "name": name,
                    "osm_type": (record.get("osm_type") or "").strip(),
                    "osm_id": int(record.get("osm_id") or 0),
                    "latitude": latitude,
                    "longitude": longitude,
                    "city_name": (record.get("city_name") or "").strip()[
                        :TAG_MAX_LENGTH
                    ],
                    "province_name": (record.get("province_name") or "").strip()[
                        :TAG_MAX_LENGTH
                    ],
                }

    def write_rows(self, path, rows):
        path.parent.mkdir(parents=True, exist_ok=True)
        opener = gzip.open if path.suffix == ".gz" else open
        with opener(path, "wt", encoding="utf-8", newline="") as handle:
            for line in PROVENANCE:
                handle.write(line + "\n")
            writer = csv.DictWriter(handle, fieldnames=FIELDNAMES)
            writer.writeheader()
            for row in sorted(
                rows, key=lambda item: (item["name"], item["osm_type"], item["osm_id"])
            ):
                writer.writerow(
                    {
                        "name": row["name"],
                        "osm_type": row["osm_type"],
                        "osm_id": row["osm_id"],
                        "latitude": f"{row['latitude']:.6f}",
                        "longitude": f"{row['longitude']:.6f}",
                        "city_name": row["city_name"],
                        "province_name": row["province_name"],
                    }
                )

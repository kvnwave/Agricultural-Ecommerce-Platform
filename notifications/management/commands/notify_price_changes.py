from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone
from django.utils.dateparse import parse_date

from notifications.services import notify_price_change, price_movement
from pricing.models import ReferencePrice


class Command(BaseCommand):
    help = "Notify farmers whose commodity's market price moved."

    def add_arguments(self, parser):
        parser.add_argument(
            "--date",
            help="Trading day to compare, as YYYY-MM-DD (default: today).",
        )
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Report which commodities moved without writing anything.",
        )

    def handle(self, *args, **options):
        trading_date = timezone.localdate()
        if options["date"]:
            parsed = parse_date(options["date"])
            if parsed is None:
                raise CommandError("--date must be a date written as YYYY-MM-DD.")
            trading_date = parsed

        # Run after snapshot_reference_prices for the same day: with no row
        # written yet there is nothing to compare, so this reports zero.
        rows = list(
            ReferencePrice.objects.filter(trading_date=trading_date)
            .select_related("category")
            .order_by("category__name", "unit")
        )

        if options["dry_run"]:
            moved = 0
            for row in rows:
                movement = price_movement(
                    row.category_id, row.unit, trading_date
                )
                if movement is None:
                    continue
                moved += 1
                latest, previous = movement
                self.stdout.write(
                    f"[dry-run] {latest.category.name} / {latest.unit}: "
                    f"₱{previous.median:.2f} → ₱{latest.median:.2f}"
                )
            self.stdout.write(
                f"Checked {len(rows)} commodity row(s); {moved} moved; "
                "nothing was sent."
            )
            return

        created = 0
        for row in rows:
            created += len(
                notify_price_change(row.category_id, row.unit, trading_date)
            )
        self.stdout.write(f"Sent {created} price-change notification(s).")

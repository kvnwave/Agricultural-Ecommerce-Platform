from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone
from django.utils.dateparse import parse_date

from pricing.services import snapshot


class Command(BaseCommand):
    help = "Write the reference price per commodity for a trading day."

    def add_arguments(self, parser):
        parser.add_argument(
            "--date",
            help="Trading day to snapshot (YYYY-MM-DD); defaults to today.",
        )

    def handle(self, *args, **options):
        raw_date = options["date"]
        if raw_date:
            # parse_date accepts real dates only; a typo must not silently
            # snapshot today instead of the day the officer named.
            trading_date = parse_date(raw_date)
            if trading_date is None:
                raise CommandError("Use --date YYYY-MM-DD.")
        else:
            trading_date = timezone.localdate()

        written, kept = snapshot(trading_date=trading_date)

        self.stdout.write(
            f"{len(written)} written for {trading_date}, "
            f"{kept} already there."
        )

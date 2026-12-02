from datetime import timedelta

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from chat.models import Offer
from listings.models import Listing
from notifications.services import notify_listing_expiring


class Command(BaseCommand):
    help = (
        "Mark listings that sat idle past the expiry window as expired; they "
        "leave public browse and search but keep their history."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--days",
            type=int,
            default=None,
            help=(
                "Idle days before a listing expires; defaults to "
                "settings.LISTING_EXPIRY_DAYS."
            ),
        )
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Report what would expire without writing anything.",
        )

    def handle(self, *args, **options):
        days = options["days"]
        if days is None:
            days = settings.LISTING_EXPIRY_DAYS
        if days < 0:
            raise CommandError("--days must be zero or more.")

        cutoff = timezone.now() - timedelta(days=days)
        live = Listing.objects.filter(
            status__in=[Listing.Status.ACTIVE, Listing.Status.SOLD_OUT]
        )
        # A pending or accepted offer is a deal in progress: the sweep leaves
        # the listing on the market until the farmer or buyer settles it, so a
        # negotiation never loses the produce it is haggling over.
        open_deals = Offer.objects.filter(
            conversation__listing_id__in=live.values("pk"),
            status__in=[Offer.Status.PENDING, Offer.Status.ACCEPTED],
        ).values("conversation__listing_id")
        on_market = live.exclude(pk__in=open_deals)
        due = on_market.filter(updated_at__lt=cutoff)
        # The reminder goes out while the listing is still listed, so the owner
        # has a few days to edit it before the sweep takes it down.
        warning = timedelta(days=settings.LISTING_EXPIRY_WARNING_DAYS)
        soon = list(
            on_market.filter(
                updated_at__gte=cutoff,
                updated_at__lt=cutoff + warning,
            ).values_list("pk", flat=True)
        )

        if options["dry_run"]:
            self.stdout.write(
                f"{len(soon)} reminder(s) would go out; "
                f"{due.count()} listing(s) would expire."
            )
            return

        for listing_id in soon:
            notify_listing_expiring(listing_id)

        with transaction.atomic():
            # Expired means selling stopped without a sold-out time, so the
            # timestamp constraint needs it cleared; the note described a
            # restock that the expired listing no longer promises.
            changed = due.update(
                status=Listing.Status.EXPIRED,
                sold_out_at=None,
                status_note="",
            )

        self.stdout.write(
            f"{len(soon)} reminder(s) sent; {changed} listing(s) expired."
        )

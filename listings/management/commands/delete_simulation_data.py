"""Remove everything ``seed_simulation`` created.

Only accounts on the simulation domain are touched, so the marketplace's real
sellers, buyers, chats and reviews survive. Deleting a farmer cascades to its
listing, likes and profile, and the image signal removes the stored objects.
"""

from django.core.management.base import BaseCommand

from accounts.models import User
from listings.management.commands.seed_simulation import SIM_DOMAIN
from listings.models import Listing, ListingImage


class Command(BaseCommand):
    help = "Delete the simulated farms created by seed_simulation, with photos."

    def add_arguments(self, parser):
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Report what would be deleted without changing anything.",
        )

    def handle(self, *args, **options):
        farmers = User.objects.filter(email__endswith=f"@{SIM_DOMAIN}")
        listings = Listing.objects.filter(farmer__in=farmers)
        photos = ListingImage.objects.filter(listing__in=listings).count()
        farmer_count = farmers.count()
        listing_count = listings.count()

        if not farmer_count and not listing_count:
            self.stdout.write("No simulated farms found.")
            return

        summary = (
            f"{farmer_count} simulated farm(s), {listing_count} listing(s), "
            f"{photos} photo(s)"
        )
        if options["dry_run"]:
            self.stdout.write(f"Would delete {summary}.")
            return

        farmers.delete()
        self.stdout.write(self.style.SUCCESS(f"Deleted {summary}."))

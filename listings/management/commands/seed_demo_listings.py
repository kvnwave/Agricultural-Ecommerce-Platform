"""Create the demonstration listings a fresh clone can browse.

Run it after the migrations on an empty database:

    python manage.py seed_demo_listings

The farmer it creates (``demo-farmer@example.com``) is exactly the account
``delete_demo_listings`` removes, so the pair is reversible. Photos are drawn
in memory and stored through the configured storage backend, which means a
clone without Supabase keys writes them to ``media/`` and a configured clone
uploads them to the bucket.
"""

from decimal import Decimal

from django.core.files.base import ContentFile
from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from accounts.models import Profile, User
from listings.demo_photos import photo_bytes, save_credits, subject_photo
from listings.models import Category, Listing, ListingImage

DEMO_EMAIL = "demo-farmer@example.com"
DEMO_USERNAME = "demo_farmer"

# One entry per listing: the fields the form asks for, plus the photo label and
# colour. Prices are in pesos per unit, matching what the browse cards show.
LISTINGS = [
    {
        "title": "Fresh Roma Tomatoes",
        "category": "tomato",
        "category_fallback": "Vegetables",
        "condition": "fresh",
        "price": "65.00",
        "unit": "kg",
        "stock": "120",
        "location": "La Trinidad, Benguet",
        "notes": "Harvested this week. Bring your own crate for orders above 20 kg.",
        "description": (
            "Firm, deep red Roma tomatoes from a highland plot in La Trinidad. "
            "Picked at first light and packed the same morning, so they hold up "
            "for a week in the chiller. Good for sari-sari resale and for "
            "cooking down into sauce."
        ),
        "colour": (178, 58, 46),
        "label": "Roma Tomatoes",
    },
    {
        "title": "Cavendish Bananas",
        "category": "banana",
        "category_fallback": "Fruits",
        "condition": "ripe",
        "price": "45.00",
        "unit": "kg",
        "stock": "300",
        "location": "Santo Tomas, Batangas",
        "notes": "Sold by the whole bunch on request. Ask for the 12 kg box price.",
        "description": (
            "Ripe Cavendish bananas from a smallholding in Batangas, cut to "
            "order so the hands arrive green-tipped and finish ripening on the "
            "way. Popular with stalls that sell by the piece."
        ),
        "colour": (206, 176, 60),
        "label": "Cavendish Bananas",
    },
    {
        "title": "Native Pechay Bundles",
        "category": "pechay",
        "category_fallback": "Vegetables",
        "condition": "fresh",
        "price": "25.00",
        "unit": "bunch",
        "stock": "80",
        "location": "Nueva Ecija",
        "notes": "Cut the evening before delivery. Keep cool and mist lightly.",
        "description": (
            "Tender native pechay, bundled by hand at eight to ten leaves each. "
            "Grown without synthetic pesticide, so you may find the occasional "
            "hole from a caterpillar. Best cooked the day it arrives."
        ),
        "colour": (74, 122, 58),
        "label": "Native Pechay",
    },
    {
        "title": "Free Kangkong Cuttings",
        "category": "kangkong",
        "category_fallback": "Vegetables",
        "condition": "fresh",
        "price": None,
        "unit": "bunch",
        "stock": "40",
        "location": "Calamba, Laguna",
        "notes": "Free to anyone who can pick up at the farm gate.",
        "description": (
            "We over-rooted this batch of kangkong and would rather give it "
            "away than compost it. Each bunch has enough stem to replant in "
            "a drum or a shallow pond."
        ),
        "colour": (46, 112, 78),
        "label": "Free Kangkong",
    },
    {
        "title": "Free-Range Eggs",
        "category": "eggs",
        "category_fallback": "Eggs",
        "condition": "fresh",
        "price": "180.00",
        "unit": "dozen",
        "stock": "60",
        "location": "Lipa, Batangas",
        "notes": "Collected daily. Bring an egg tray if you can.",
        "description": (
            "Brown eggs from a small free-range flock fed on kitchen scraps and "
            "cracked corn. Yolks run deep orange and the shells vary in size, "
            "which is the honest sign of a real flock rather than a battery."
        ),
        "colour": (196, 168, 132),
        "label": "Free-Range Eggs",
    },
    {
        "title": "Organic Dinorado Rice",
        "category": "rice",
        "category_fallback": "Grains and Cereals",
        "condition": "fresh",
        "price": "55.00",
        "unit": "kg",
        "stock": "500",
        "location": "Munoz, Nueva Ecija",
        "notes": "Milled to order. 50 kg sacks available for resellers.",
        "description": (
            "Dinorado rice grown without synthetic fertiliser and milled the "
            "week it ships, so it keeps the aroma that supermarket bags lose. "
            "Sticky when cooked, which suits arroz caldo and kakanin."
        ),
        "colour": (150, 138, 112),
        "label": "Dinorado Rice",
        "bulk_order": True,
    },
    {
        "title": "Carabao Mangoes",
        "category": "mango",
        "category_fallback": "Fruits",
        "condition": "ripe",
        "price": "120.00",
        "unit": "kg",
        "stock": "0",
        "status": "sold_out",
        "status_note": "Next harvest expected in the first week of January.",
        "location": "Guimba, Nueva Ecija",
        "notes": "Sold out for this season. Message me to reserve the next pick.",
        "description": (
            "Sweet Carabao mangoes from a ten-tree orchard, picked at the "
            "shoulder of the season when the sugar is highest. This batch went "
            "to a single buyer in Manila."
        ),
        "colour": (214, 158, 44),
        "label": "Carabao Mangoes",
    },
    {
        "title": "Wild Forest Honey",
        "category": "honey-and-bee-products",
        "category_fallback": "Honey and Bee Products",
        "condition": "fresh",
        "price": "420.00",
        "unit": "liter",
        "stock": "25",
        "location": "Tanay, Rizal",
        "notes": "Raw and unheated, so it will crystallise in the cold months.",
        "description": (
            "Honey harvested from hives kept at the edge of the Tanay forest, "
            "bottled raw and unfiltered. It crystallises over time, which is "
            "what raw honey does; warm the bottle in water to loosen it."
        ),
        "colour": (176, 122, 40),
        "label": "Forest Honey",
    },
]


# The Wikipedia article whose lead photograph shows this produce.
ARTICLES = {
    "Roma Tomatoes": "Tomato",
    "Cavendish Bananas": "Cavendish banana",
    "Native Pechay": "Bok choy",
    "Free Kangkong": "Water spinach",
    "Free-Range Eggs": "Egg as food",
    "Dinorado Rice": "Rice",
    "Carabao Mangoes": "Carabao mango",
    "Forest Honey": "Honey",
}


class Command(BaseCommand):
    help = "Create a demo farmer with sample listings and generated photos."

    def add_arguments(self, parser):
        parser.add_argument(
            "--keep",
            action="store_true",
            help="Leave an existing demo farmer alone instead of reseeding.",
        )
        parser.add_argument(
            "--drawn-photos",
            action="store_true",
            help="Skip Wikimedia Commons and draw every card photo instead.",
        )

    def handle(self, *args, **options):
        existing = User.objects.filter(email=DEMO_EMAIL)
        if existing.exists() and options["keep"]:
            self.stdout.write("Demo farmer already exists; nothing to do.")
            return

        with transaction.atomic():
            if existing.exists():
                existing.delete()
                self.stdout.write("Removed the previous demo farmer and its listings.")

            farmer = User.objects.create_user(
                username=DEMO_USERNAME,
                email=DEMO_EMAIL,
            )
            # Nothing signs in as the demo farmer, so it has no password to leak.
            farmer.set_unusable_password()
            farmer.save(update_fields=["password"])

            profile = farmer.profile
            profile.display_name = "Demo Farm"
            profile.role = Profile.Role.FARMER
            profile.location = "La Trinidad, Benguet"
            profile.save()

            created = 0
            credits = {}
            for spec in LISTINGS:
                category = self._category(spec)
                if category is None:
                    self.stderr.write(
                        f"No category for {spec['title']}; run the migrations first."
                    )
                    continue

                price = Decimal(spec["price"]) if spec.get("price") else None
                listing = Listing(
                    farmer=farmer,
                    category=category,
                    title=spec["title"],
                    description=spec["description"],
                    condition=spec["condition"],
                    price=price,
                    is_free=price is None,
                    unit=spec["unit"],
                    stock_quantity=Decimal(spec["stock"]),
                    available_on=timezone.localdate(),
                    bulk_order=spec.get("bulk_order", False),
                    meetup_location=spec["location"],
                    meetup_notes=spec.get("notes", ""),
                    status=spec.get("status", Listing.Status.ACTIVE),
                    status_note=spec.get("status_note", ""),
                )
                listing.full_clean()
                listing.save()

                data, credit = (None, None)
                if not options["drawn_photos"]:
                    found = subject_photo(ARTICLES.get(spec["label"], ""))
                    if found:
                        data, credit = found
                if data is None:
                    data = photo_bytes(spec["label"], spec["colour"])
                else:
                    credits[listing.title] = credit

                photo = ListingImage(listing=listing, position=0, alt_text=listing.title)
                photo.image.save(f"{listing.public_id}.jpg", ContentFile(data), save=False)
                photo.save()
                created += 1

            if created:
                self.stdout.write(
                    self.style.SUCCESS(
                        f"Created {created} demo listing(s) for {DEMO_EMAIL}."
                    )
                )
            else:
                self.stdout.write("No demo listings were created.")

        if credits:
            path = save_credits(credits)
            self.stdout.write(f"Photo credits recorded in {path}.")

    def _category(self, spec):
        """Prefer the subcategory's slug, then its name, then the parent slug."""

        return (
            Category.objects.filter(slug=spec["category"]).first()
            or Category.objects.filter(name__iexact=spec["category_fallback"]).first()
        )

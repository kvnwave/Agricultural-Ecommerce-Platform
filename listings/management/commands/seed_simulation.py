"""Fill the marketplace with 50 simulated farms for screenshots and demos.

Each simulated account is a farmer with one listing, a Filipino display name,
a place in the Philippines, a profile photo and a drawn produce photo, so the
browse grid, the category pages and the 24-per-page pagination behave like a
marketplace with real traffic instead of two farms.

    python manage.py seed_simulation            # create (or reseed) 50 farms
    python manage.py seed_simulation --count 12 --no-avatars
    python manage.py delete_simulation_data     # remove them again

Every account it creates uses the ``@sim.example.com`` domain, which is the
only thing ``delete_simulation_data`` matches on, so real accounts are never
touched. Profile photos come from randomuser.me, a portrait set published for
demos and prototypes; no photograph of a private individual is scraped.
"""

import unicodedata
import urllib.error
import urllib.request
from decimal import Decimal

from allauth.account.models import EmailAddress
from django.core.files.base import ContentFile
from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from accounts.models import Profile, User
from listings.demo_photos import photo_bytes, save_credits, subject_photo
from listings.models import Category, Listing, ListingImage

SIM_DOMAIN = "sim.example.com"
PORTRAIT_URL = "https://randomuser.me/api/portraits/{gender}/{index}.jpg"
PORTRAIT_STRIDE = 3

# Names are invented personas, not real sellers. Gender only picks which
# portrait directory to read, so a photo matches the name on the card.
PEOPLE = [
    ("Maria Santos", "women"),
    ("Rosa Mendoza", "women"),
    ("Liza Bautista", "women"),
    ("Ana Villanueva", "women"),
    ("Corazon Dela Cruz", "women"),
    ("Elena Ramos", "women"),
    ("Grace Aquino", "women"),
    ("Jocelyn Ferrer", "women"),
    ("Marilou Navarro", "women"),
    ("Nena Pascual", "women"),
    ("Perla Domingo", "women"),
    ("Rowena Salazar", "women"),
    ("Sheila Mercado", "women"),
    ("Teresa Gonzales", "women"),
    ("Vilma Castro", "women"),
    ("Aileen Robles", "women"),
    ("Bernadette Cruz", "women"),
    ("Cecilia Padilla", "women"),
    ("Divina Lagman", "women"),
    ("Estela Marquez", "women"),
    ("Flora Antonio", "women"),
    ("Gloria Reyes", "women"),
    ("Hazel Tumibay", "women"),
    ("Imelda Soriano", "women"),
    ("Jasmine Villamor", "women"),
    ("Jun Dela Cruz", "men"),
    ("Pedro Alcantara", "men"),
    ("Ricardo Lim", "men"),
    ("Benjie Tupas", "men"),
    ("Carlos Mendoza", "men"),
    ("Dante Rivera", "men"),
    ("Efren Bacalso", "men"),
    ("Feliciano Ordoñez", "men"),
    ("Gregorio Abella", "men"),
    ("Hernan Dalman", "men"),
    ("Isidro Calvo", "men"),
    ("Joel Magbanua", "men"),
    ("Kelvin Apostol", "men"),
    ("Leonardo Fuentes", "men"),
    ("Manuel Ybañez", "men"),
    ("Nestor Cabral", "men"),
    ("Oscar Dumlao", "men"),
    ("Pablo Agustin", "men"),
    ("Quirino Bello", "men"),
    ("Rodrigo Escano", "men"),
    ("Samuel Tion", "men"),
    ("Teodoro Agbayani", "men"),
    ("Ulysses Pamintuan", "men"),
    ("Vicente Lumbao", "men"),
    ("Wilfredo Cariño", "men"),
]

# (title, category slug, fallback category name, unit, price, stock, condition,
#  description). An empty price makes the listing free.
PRODUCE = [
    (
        "Fresh Roma Tomatoes",
        "tomato",
        "Vegetables",
        "kg",
        "65.00",
        "120",
        "fresh",
        "Picked at first light and packed the same morning, firm enough to travel.",
    ),
    (
        "Native Pechay",
        "vegetables",
        "Vegetables",
        "bunch",
        "25.00",
        "80",
        "fresh",
        "Bundled by hand at eight leaves each and grown without synthetic pesticide.",
    ),
    (
        "Upland Carrots",
        "root-crops-and-tubers",
        "Root Crops and Tubers",
        "kg",
        "70.00",
        "150",
        "fresh",
        "Cold-climate carrots from a highland plot, sweet and snap-crisp.",
    ),
    (
        "Highland Cabbage",
        "vegetables",
        "Vegetables",
        "kg",
        "55.00",
        "200",
        "fresh",
        "Tight heads that hold up in transit, cut to order for sacks.",
    ),
    (
        "Ampalaya",
        "bitter-melon",
        "Vegetables",
        "kg",
        "80.00",
        "60",
        "fresh",
        "Small-fruited ampalaya with a proper bitter bite, picked young.",
    ),
    (
        "Long Purple Eggplant",
        "eggplant",
        "Vegetables",
        "kg",
        "60.00",
        "90",
        "fresh",
        "Glossy long eggplant, the kind that keeps its shape in pinakbet.",
    ),
    (
        "Okra Fingers",
        "okra",
        "Vegetables",
        "kg",
        "55.00",
        "70",
        "fresh",
        "Tender okra picked at finger length, before the fibres harden.",
    ),
    (
        "Kalabasa Squash",
        "squash",
        "Vegetables",
        "kg",
        "35.00",
        "110",
        "fresh",
        "Deep orange flesh that caramelises well, sold by the wedge or whole.",
    ),
    (
        "String Beans",
        "vegetables",
        "Vegetables",
        "kg",
        "65.00",
        "85",
        "fresh",
        "Snap-fresh sitaw, cut in the morning and cooled straight away.",
    ),
    (
        "Kamote Sweet Potato",
        "root-crops-and-tubers",
        "Root Crops and Tubers",
        "kg",
        "40.00",
        "160",
        "fresh",
        "Violet-fleshed kamote, good for ginataan and for roasting.",
    ),
    (
        "Cassava Tubers",
        "root-crops-and-tubers",
        "Root Crops and Tubers",
        "kg",
        "30.00",
        "200",
        "fresh",
        "Long cassava roots lifted the same day; best used within a week.",
    ),
    (
        "Ginger",
        "vegetables",
        "Vegetables",
        "kg",
        "120.00",
        "60",
        "fresh",
        "Fat, low-fibre rhizomes with a clean bite, stored dry.",
    ),
    (
        "Native Garlic",
        "vegetables",
        "Vegetables",
        "kg",
        "160.00",
        "45",
        "fresh",
        "Small-clove native garlic, more aromatic than the imported bulbs.",
    ),
    (
        "Red Onions",
        "vegetables",
        "Vegetables",
        "kg",
        "140.00",
        "75",
        "fresh",
        "Cured red onions that keep for weeks in a dry basket.",
    ),
    (
        "Siling Labuyo",
        "herbs-and-spices",
        "Herbs and Spices",
        "kg",
        "220.00",
        "20",
        "fresh",
        "Small but fierce, handled with gloves and packed in ventilated bags.",
    ),
    (
        "Calamansi",
        "fruits",
        "Fruits",
        "kg",
        "90.00",
        "60",
        "ripe",
        "Thin-skinned calamansi with plenty of juice, picked at full colour.",
    ),
    (
        "Carabao Mangoes",
        "mango",
        "Fruits",
        "kg",
        "130.00",
        "40",
        "ripe",
        "Picked at the shoulder of the season, when the sugar peaks.",
    ),
    (
        "Cavendish Bananas",
        "banana",
        "Fruits",
        "kg",
        "45.00",
        "300",
        "ripe",
        "Cut to order so the hands finish ripening on the way to market.",
    ),
    (
        "Solo Papaya",
        "fruits",
        "Fruits",
        "kg",
        "50.00",
        "70",
        "ripe",
        "Small solo papaya with orange flesh, good for breakfast and pickling.",
    ),
    (
        "Queen Pineapple",
        "fruits",
        "Fruits",
        "piece",
        "60.00",
        "90",
        "ripe",
        "Fragrant queen pineapple, sweeter and less acidic than the big varieties.",
    ),
    (
        "Watermelon",
        "fruits",
        "Fruits",
        "piece",
        "120.00",
        "25",
        "ripe",
        "Field-ripened and thumped by hand, sold whole only.",
    ),
    (
        "Young Coconut",
        "coconut",
        "Fruits",
        "piece",
        "40.00",
        "100",
        "fresh",
        "Buko cut the same morning, water still sweet.",
    ),
    (
        "Hass Avocado",
        "fruits",
        "Fruits",
        "kg",
        "150.00",
        "35",
        "ripe",
        "Tree-ripened Hass that arrives firm and finishes on the counter.",
    ),
    (
        "Lanzones",
        "fruits",
        "Fruits",
        "kg",
        "180.00",
        "30",
        "ripe",
        "Sweet lanzones from a small orchard, packed in leaves.",
    ),
    (
        "Rambutan",
        "fruits",
        "Fruits",
        "kg",
        "120.00",
        "40",
        "ripe",
        "Bright red fruit, easy to peel, eaten within days of picking.",
    ),
    (
        "Pomelo",
        "fruits",
        "Fruits",
        "piece",
        "90.00",
        "25",
        "ripe",
        "Heavy for its size, which is how you know it is juicy.",
    ),
    (
        "Dinorado Rice",
        "rice",
        "Grains and Cereals",
        "kg",
        "55.00",
        "500",
        "fresh",
        "Milled to order, so it keeps the aroma that bagged rice loses.",
    ),
    (
        "White Corn",
        "corn",
        "Grains and Cereals",
        "kg",
        "40.00",
        "120",
        "fresh",
        "Fresh white corn, boiled or grilled the day it is delivered.",
    ),
    (
        "Mung Beans",
        "legumes-and-beans",
        "Legumes and Beans",
        "kg",
        "110.00",
        "60",
        "fresh",
        "Cleaned and sun-dried mung beans, sorted by hand.",
    ),
    (
        "Raw Peanuts",
        "nuts-and-seeds",
        "Nuts and Seeds",
        "kg",
        "130.00",
        "50",
        "fresh",
        "Shelled raw peanuts, good for boiling or for peanut brittle.",
    ),
    (
        "Arabica Coffee Beans",
        "processed-farm-products",
        "Processed Farm Products",
        "kg",
        "380.00",
        "25",
        "fresh",
        "Hand-picked, fully washed and dried on raised beds.",
    ),
    (
        "Cacao Beans",
        "processed-farm-products",
        "Processed Farm Products",
        "kg",
        "210.00",
        "40",
        "processing",
        "Fermented and sun-dried beans, ready for roasting.",
    ),
    (
        "Muscovado Sugar",
        "processed-farm-products",
        "Processed Farm Products",
        "kg",
        "95.00",
        "60",
        "fresh",
        "Unrefined cane sugar with the molasses still in it.",
    ),
    (
        "Coconut Vinegar",
        "processed-farm-products",
        "Processed Farm Products",
        "liter",
        "75.00",
        "40",
        "fresh",
        "Naturally fermented tuba vinegar with no additives.",
    ),
    (
        "Cacao Tablea",
        "processed-farm-products",
        "Processed Farm Products",
        "piece",
        "15.00",
        "200",
        "processing",
        "Hand-rolled tablea discs for thick sikwate.",
    ),
    (
        "Wild Forest Honey",
        "honey-and-bee-products",
        "Honey and Bee Products",
        "liter",
        "450.00",
        "18",
        "fresh",
        "Raw and unfiltered; it will crystallise in cold weather.",
    ),
    (
        "Free-Range Eggs",
        "eggs",
        "Eggs",
        "dozen",
        "190.00",
        "60",
        "fresh",
        "Collected daily from a small flock; shells vary in size and colour.",
    ),
    (
        "Duck Eggs",
        "eggs",
        "Eggs",
        "piece",
        "22.00",
        "150",
        "fresh",
        "Fresh itlog ng pato, collected the same week.",
    ),
    (
        "Native Chicken",
        "poultry",
        "Poultry",
        "kg",
        "260.00",
        "20",
        "fresh",
        "Free-range native chicken, dressed to order and chilled.",
    ),
    (
        "Live Tilapia",
        "fish",
        "Fish",
        "kg",
        "130.00",
        "40",
        "fresh",
        "Held in clean water until pickup, so it reaches the pan fresh.",
    ),
    (
        "Bangus",
        "fish",
        "Fish",
        "kg",
        "180.00",
        "35",
        "fresh",
        "Milkfish from a brackish pond, cleaned and deboned on request.",
    ),
    (
        "Tiger Prawns",
        "shellfish-and-crustaceans",
        "Shellfish and Crustaceans",
        "kg",
        "480.00",
        "15",
        "fresh",
        "Large heads-on prawns, packed in ice for transport.",
    ),
    (
        "Fresh Squid",
        "shellfish-and-crustaceans",
        "Shellfish and Crustaceans",
        "kg",
        "320.00",
        "18",
        "fresh",
        "Cleaned squid tubes with tentacles, landed the same morning.",
    ),
    (
        "Dried Dilis",
        "dried-and-processed-seafood",
        "Dried and Processed Seafood",
        "kg",
        "380.00",
        "25",
        "fresh",
        "Sun-dried anchovies, salted lightly and packed dry.",
    ),
    (
        "Oyster Mushrooms",
        "mushrooms",
        "Mushrooms",
        "kg",
        "220.00",
        "12",
        "fresh",
        "Grown on sawdust bags; best cooked within three days.",
    ),
    (
        "Fresh Basil",
        "herbs-and-spices",
        "Herbs and Spices",
        "bunch",
        "40.00",
        "30",
        "fresh",
        "Sweet basil cut to order, stems in water until pickup.",
    ),
    (
        "Tomato Seedlings",
        "seeds-and-planting-material",
        "Seeds and Planting Material",
        "tray",
        "180.00",
        "20",
        "fresh",
        "Three-week-old seedlings in trays, hardened off and ready to plant.",
    ),
    (
        "Rice Bran",
        "animal-feed",
        "Animal Feed",
        "sack",
        "320.00",
        "25",
        "fresh",
        "Fresh bran from a local mill, good for swine and poultry feed.",
    ),
    (
        "Organic Fertilizer",
        "farm-inputs",
        "Farm Inputs",
        "sack",
        "450.00",
        "15",
        "fresh",
        "Vermicast mixed with rice hull, aged six weeks.",
    ),
    (
        "Free Kangkong Cuttings",
        "vegetables",
        "Vegetables",
        "bunch",
        "",
        "40",
        "fresh",
        "Over-rooted cuttings, free to anyone picking up at the farm gate.",
    ),
]

# A farm sells what its region grows, so the place matches the produce.
LOCATIONS = [
    "La Trinidad, Benguet",
    "Nueva Ecija",
    "Atok, Benguet",
    "Buguias, Benguet",
    "Nueva Ecija",
    "Pangasinan",
    "Ilocos Sur",
    "Nueva Ecija",
    "Batangas",
    "Tarlac",
    "Tarlac",
    "Ilocos Norte",
    "Ilocos Norte",
    "Nueva Ecija",
    "Batangas",
    "Batangas",
    "Guimba, Nueva Ecija",
    "Santo Tomas, Batangas",
    "Laguna",
    "Cavite",
    "Tarlac",
    "Quezon",
    "Davao del Sur",
    "Paete, Laguna",
    "Davao del Sur",
    "Batangas",
    "Munoz, Nueva Ecija",
    "Isabela",
    "Ilocos Sur",
    "Isabela",
    "Benguet",
    "Davao del Sur",
    "Antique",
    "Quezon",
    "Davao del Sur",
    "Tanay, Rizal",
    "Lipa, Batangas",
    "Pateros, Metro Manila",
    "Batangas",
    "Nueva Ecija",
    "Dagupan, Pangasinan",
    "Capiz",
    "Zamboanga City",
    "Cebu",
    "Silang, Cavite",
    "La Trinidad, Benguet",
    "Nueva Ecija",
    "Nueva Ecija",
    "Benguet",
    "Laguna",
]

# Listings that have already sold out, with the restock note buyers see.
SOLD_OUT = {
    "Rambutan": "Next pick is in the first week of the month.",
    "Tiger Prawns": "Waiting on the next good catch; message me to reserve.",
}

# The Wikipedia article whose lead photograph shows this produce. A title
# without an entry, or an article without a lead image, keeps the drawn card.
ARTICLES = {
    "Fresh Roma Tomatoes": "Tomato",
    "Native Pechay": "Bok choy",
    "Upland Carrots": "Carrot",
    "Highland Cabbage": "Cabbage",
    "Ampalaya": "Bitter melon",
    "Long Purple Eggplant": "Eggplant",
    "Okra Fingers": "Okra",
    "Kalabasa Squash": "Cucurbita maxima",
    "String Beans": "Yardlong bean",
    "Kamote Sweet Potato": "Sweet potato",
    "Cassava Tubers": "Cassava",
    "Ginger": "Ginger",
    "Native Garlic": "Garlic",
    "Red Onions": "Red onion",
    "Siling Labuyo": "Capsicum frutescens",
    "Calamansi": "Calamansi",
    "Carabao Mangoes": "Carabao mango",
    "Cavendish Bananas": "Cavendish banana",
    "Solo Papaya": "Papaya",
    "Queen Pineapple": "Pineapple",
    "Watermelon": "Watermelon",
    "Young Coconut": "Coconut",
    "Hass Avocado": "Avocado",
    "Lanzones": "Lansium parasiticum",
    "Rambutan": "Rambutan",
    "Pomelo": "Pomelo",
    "Dinorado Rice": "Rice",
    "White Corn": "Maize",
    "Mung Beans": "Mung bean",
    "Raw Peanuts": "Peanut",
    "Arabica Coffee Beans": "Coffea arabica",
    "Cacao Beans": "Theobroma cacao",
    "Muscovado Sugar": "Muscovado",
    "Coconut Vinegar": "Vinegar",
    "Cacao Tablea": "Tablea",
    "Wild Forest Honey": "Honey",
    "Free-Range Eggs": "Egg as food",
    "Duck Eggs": "Balut (food)",
    "Native Chicken": "Chicken as food",
    "Live Tilapia": "Nile tilapia",
    "Bangus": "Milkfish",
    "Tiger Prawns": "Penaeus monodon",
    "Fresh Squid": "Squid as food",
    "Dried Dilis": "Anchovy",
    "Oyster Mushrooms": "Pleurotus ostreatus",
    "Fresh Basil": "Basil",
    "Tomato Seedlings": "Seedling",
    "Rice Bran": "Bran",
    "Organic Fertilizer": "Vermicompost",
    "Free Kangkong Cuttings": "Water spinach",
}

# Card photo colours, cycled so neighbouring cards in the grid differ.
PALETTE = [
    (176, 74, 58),
    (196, 156, 62),
    (74, 122, 58),
    (46, 112, 78),
    (150, 100, 60),
    (120, 92, 140),
    (188, 118, 72),
    (96, 112, 148),
    (168, 88, 104),
    (132, 138, 84),
]


def username_for(name):
    """Build a handle that satisfies the marketplace username policy."""

    ascii_name = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    handle = "".join(
        character if character.isalnum() else "_" for character in ascii_name.lower()
    )
    return "_".join(part for part in handle.split("_") if part)[:30]


def portrait_bytes(gender, slot):
    """Download one prototype portrait, or None when the network is down."""

    index = (slot * PORTRAIT_STRIDE) % 100
    url = PORTRAIT_URL.format(gender=gender, index=index)
    try:
        with urllib.request.urlopen(url, timeout=20) as response:
            return response.read()
    except (urllib.error.URLError, TimeoutError, OSError):
        return None


class Command(BaseCommand):
    help = "Create simulated farms with one listing each, for data simulation."

    def add_arguments(self, parser):
        parser.add_argument(
            "--count",
            type=int,
            default=len(PEOPLE),
            help=f"How many simulated farms to create (max {len(PEOPLE)}).",
        )
        parser.add_argument(
            "--keep",
            action="store_true",
            help="Leave existing simulated farms alone instead of reseeding.",
        )
        parser.add_argument(
            "--no-avatars",
            action="store_true",
            help="Skip the profile photos and keep the initial-letter avatars.",
        )
        parser.add_argument(
            "--drawn-photos",
            action="store_true",
            help="Skip Wikimedia Commons and draw every card photo instead.",
        )

    def handle(self, *args, **options):
        count = max(1, min(options["count"], len(PEOPLE), len(PRODUCE)))
        existing = User.objects.filter(email__endswith=f"@{SIM_DOMAIN}")
        if existing.exists():
            if options["keep"]:
                self.stdout.write("Simulated farms already exist; nothing to do.")
                return
            existing.delete()
            self.stdout.write("Removed the previous simulated farms and their listings.")

        want_avatars = not options["no_avatars"]
        self.credits = {}
        created = 0
        avatar_failures = 0
        skipped = []
        slots = {"women": 0, "men": 0}

        for index in range(count):
            name, gender = PEOPLE[index]
            produce = PRODUCE[index]
            try:
                with transaction.atomic():
                    made, got_avatar = self._create_farm(
                        name,
                        gender,
                        LOCATIONS[index],
                        produce,
                        slots,
                        want_avatars,
                        use_real_photos=not options["drawn_photos"],
                    )
                if made:
                    created += 1
                if want_avatars and not got_avatar:
                    avatar_failures += 1
            except Exception as error:  # Report and keep going; one bad row is not fatal.
                skipped.append((name, f"{type(error).__name__}: {error}"))

        summary = f"Created {created} simulated farm(s) at @{SIM_DOMAIN}."
        self.stdout.write(self.style.SUCCESS(summary))
        if avatar_failures:
            self.stderr.write(
                f"{avatar_failures} profile photo(s) could not be downloaded."
            )
        for name, reason in skipped:
            self.stderr.write(f"Skipped {name}: {reason}")
        if self.credits:
            path = save_credits(self.credits)
            self.stdout.write(f"Photo credits recorded in {path}.")

    def _create_farm(
        self,
        name,
        gender,
        location,
        produce,
        slots,
        want_avatars,
        use_real_photos=True,
    ):
        """Create one farmer, its profile photo, and its single listing."""

        title, slug, fallback, unit, price, stock, condition, description = produce
        username = username_for(name)

        farmer = User.objects.create_user(
            username=username,
            email=f"{username}@{SIM_DOMAIN}",
        )
        # Nothing signs in as a simulated farm.
        farmer.set_unusable_password()
        farmer.save(update_fields=["password"])

        profile = farmer.profile
        profile.display_name = name
        profile.role = Profile.Role.FARMER
        profile.location = location
        got_avatar = False
        if want_avatars:
            slot = slots[gender]
            slots[gender] = slot + 1
            photo = portrait_bytes(gender, slot)
            if photo:
                profile.avatar.save(f"{username}.jpg", ContentFile(photo), save=False)
                got_avatar = True
        profile.save()

        EmailAddress.objects.create(
            user=farmer, email=farmer.email, verified=True, primary=True
        )

        category = self._category(slug, fallback)
        if category is None:
            raise RuntimeError("category missing; run the migrations first")

        sold_note = SOLD_OUT.get(title, "")
        price_value = Decimal(price) if price else None
        listing = Listing(
            farmer=farmer,
            category=category,
            title=title,
            description=description,
            condition=condition,
            price=price_value,
            is_free=price_value is None,
            unit=unit,
            stock_quantity=Decimal(stock),
            available_on=timezone.localdate(),
            bulk_order=title in {"Dinorado Rice", "Highland Cabbage"},
            meetup_location=location,
            meetup_notes="Message me in the app to arrange pickup.",
            status=Listing.Status.SOLD_OUT if sold_note else Listing.Status.ACTIVE,
            status_note=sold_note,
        )
        listing.full_clean()
        listing.save()

        data = None
        if use_real_photos:
            found = subject_photo(ARTICLES.get(title, ""))
            if found:
                data, credit = found
                self.credits[title] = credit
        if data is None:
            data = photo_bytes(title, PALETTE[len(title) % len(PALETTE)])

        photo = ListingImage(listing=listing, position=0, alt_text=listing.title)
        photo.image.save(f"{username}.jpg", ContentFile(data), save=False)
        photo.save()
        return True, got_avatar

    def _category(self, slug, fallback):
        """Prefer the leaf category, then its parent's display name."""

        return (
            Category.objects.filter(slug=slug).first()
            or Category.objects.filter(name__iexact=fallback).first()
        )

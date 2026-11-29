"""Seed taxonomy of goods farmers sell in Philippine wet markets.

The tree is two levels deep: a parent category (for example
"Vegetables") and its subcategories ("Tomato", "Okra"). Names are
English; the local market word follows in parentheses only when the
English name is uncommon locally ("Bitter Melon (Ampalaya)", "Water
Spinach (Kangkong)"). Everyday terms stay English only ("Animal
Feed", "Tomato", "Rice"). Slugs stay English and globally unique, and
every category carries a hardcoded URL-safe public ID so its URL never
depends on the slug or the database primary key.

This module is input to ``0009_seed_category_tree``; the existing
seed migration convention in this project is a data migration, so
changes to the taxonomy need their own migration instead of editing
this list in place. ``0010_category_tagalog_names`` and
``0011_plain_english_category_names`` replay ``name`` onto existing
rows. The id and slug values are frozen here so a rebuild from an
empty database seeds the same identifiers.
"""

CATEGORY_TREE = [
    {
        "id": "rmA0EMho",
        "name": "Vegetables",
        "slug": "vegetables",
        "children": [
            {
                "id": "gz2lUkTr",
                "name": "Tomato",
                "slug": "tomato",
            },
            {
                "id": "gANowTlM",
                "name": "Eggplant",
                "slug": "eggplant",
            },
            {
                "id": "w1jh9LUu",
                "name": "Okra",
                "slug": "okra",
            },
            {
                "id": "lOqGzzGa",
                "name": "Bitter Melon (Ampalaya)",
                "slug": "bitter-melon",
            },
            {
                "id": "o0mK3nuW",
                "name": "Squash",
                "slug": "squash",
            },
            {
                "id": "riIzYsny",
                "name": "Chayote (Sayote)",
                "slug": "chayote",
            },
            {
                "id": "KAbgD8I1",
                "name": "Cucumber",
                "slug": "cucumber",
            },
            {
                "id": "BsLmSrhr",
                "name": "Radish",
                "slug": "radish",
            },
            {
                "id": "ujyaEFJt",
                "name": "Carrot",
                "slug": "carrot",
            },
            {
                "id": "llPYRHZ_",
                "name": "Cabbage",
                "slug": "cabbage",
            },
            {
                "id": "H44fyFQl",
                "name": "Chinese Cabbage (Pechay)",
                "slug": "chinese-cabbage",
            },
            {
                "id": "RR-nGlH2",
                "name": "Water Spinach (Kangkong)",
                "slug": "water-spinach",
            },
            {
                "id": "x-3hRtGO",
                "name": "Malabar Spinach (Alugbati)",
                "slug": "malabar-spinach",
            },
            {
                "id": "08q7Vnog",
                "name": "Jute Mallow (Saluyot)",
                "slug": "jute-mallow",
            },
            {
                "id": "vlG9crj5",
                "name": "Moringa (Malunggay)",
                "slug": "moringa",
            },
            {
                "id": "IuG5E2Sf",
                "name": "Mustard Greens (Mustasa)",
                "slug": "mustard-greens",
            },
            {
                "id": "U7P7aeiR",
                "name": "Lettuce",
                "slug": "lettuce",
            },
            {
                "id": "CKglZCQr",
                "name": "Broccoli",
                "slug": "broccoli",
            },
            {
                "id": "azZE0bj9",
                "name": "Cauliflower",
                "slug": "cauliflower",
            },
            {
                "id": "tcWXnuaF",
                "name": "Chinese Broccoli (Kailan)",
                "slug": "chinese-broccoli",
            },
            {
                "id": "rIxKc8n_",
                "name": "Snap Beans (Bitsuelas)",
                "slug": "snap-beans",
            },
            {
                "id": "AbMFQBlt",
                "name": "String Beans (Sitaw)",
                "slug": "string-beans",
            },
            {
                "id": "UAbCBdBZ",
                "name": "Winged Beans (Sigarilyas)",
                "slug": "winged-beans",
            },
            {
                "id": "Lvot89UQ",
                "name": "Hyacinth Beans (Bataw)",
                "slug": "hyacinth-beans",
            },
            {
                "id": "rD7JOAM3",
                "name": "Lima Beans (Patani)",
                "slug": "lima-beans",
            },
            {
                "id": "Ir-RCoxB",
                "name": "Snow Peas (Chicharo)",
                "slug": "snow-peas",
            },
            {
                "id": "iTQqyXxT",
                "name": "Garden Peas",
                "slug": "garden-peas",
            },
            {
                "id": "zLJactIi",
                "name": "Bell Pepper",
                "slug": "bell-pepper",
            },
            {
                "id": "LitDY2SN",
                "name": "Chili Pepper",
                "slug": "chili-pepper",
            },
            {
                "id": "B485BzV4",
                "name": "Bottle Gourd (Upo)",
                "slug": "bottle-gourd",
            },
            {
                "id": "VB5Sh4r7",
                "name": "Sponge Gourd (Patola)",
                "slug": "sponge-gourd",
            },
            {
                "id": "88qKfTIc",
                "name": "Winter Melon (Kundol)",
                "slug": "winter-melon",
            },
            {
                "id": "RrSNKi9H",
                "name": "Bamboo Shoots",
                "slug": "bamboo-shoots",
            },
            {
                "id": "ta_rS3nB",
                "name": "Banana Blossom",
                "slug": "banana-blossom",
            },
            {
                "id": "JcC8K4t0",
                "name": "Bean Sprouts",
                "slug": "bean-sprouts",
            },
            {
                "id": "s-AWx795",
                "name": "Asparagus",
                "slug": "asparagus",
            },
            {
                "id": "qVPPr74b",
                "name": "Celery",
                "slug": "celery",
            },
            {
                "id": "U8OihSP5",
                "name": "Chinese Celery (Kinchay)",
                "slug": "chinese-celery",
            },
            {
                "id": "ar2MN3kX",
                "name": "Garlic Chives (Kuchay)",
                "slug": "garlic-chives",
            },
            {
                "id": "gNzRVwr9",
                "name": "Spring Onion",
                "slug": "spring-onion",
            },
            {
                "id": "WmsQwFG0",
                "name": "Watercress",
                "slug": "watercress",
            },
            {
                "id": "UR1TKX56",
                "name": "Fern Shoots (Pako)",
                "slug": "fern-shoots",
            },
            {
                "id": "aWNcAGa7",
                "name": "Sweet Potato Tops",
                "slug": "sweet-potato-tops",
            },
            {
                "id": "w3p2ry7N",
                "name": "Cassava Leaves",
                "slug": "cassava-leaves",
            },
        ],
    },
    {
        "id": "8lunTRVU",
        "name": "Fruits",
        "slug": "fruits",
        "children": [
            {
                "id": "a_CJH0Zr",
                "name": "Banana",
                "slug": "banana",
            },
            {
                "id": "q25csY_D",
                "name": "Mango",
                "slug": "mango",
            },
            {
                "id": "ma5knINp",
                "name": "Coconut",
                "slug": "coconut",
            },
            {
                "id": "7LN0bxeq",
                "name": "Pineapple",
                "slug": "pineapple",
            },
            {
                "id": "hkHhYUFA",
                "name": "Papaya",
                "slug": "papaya",
            },
            {
                "id": "wqQ6zfpb",
                "name": "Watermelon",
                "slug": "watermelon",
            },
            {
                "id": "jETiivw2",
                "name": "Melon",
                "slug": "melon",
            },
            {
                "id": "OFn2UTxc",
                "name": "Calamansi",
                "slug": "calamansi",
            },
            {
                "id": "Jm-GBt8K",
                "name": "Pomelo",
                "slug": "pomelo",
            },
            {
                "id": "bpZ81qVD",
                "name": "Guava",
                "slug": "guava",
            },
            {
                "id": "zGhIEE3e",
                "name": "Avocado",
                "slug": "avocado",
            },
            {
                "id": "_gZWz3Yf",
                "name": "Red Dragon Fruit",
                "slug": "red-dragon-fruit",
            },
            {
                "id": "ENAJzv_r",
                "name": "Jackfruit",
                "slug": "jackfruit",
            },
            {
                "id": "HMEZuzHr",
                "name": "Durian",
                "slug": "durian",
            },
            {
                "id": "q82GCGtk",
                "name": "Lanzones",
                "slug": "lanzones",
            },
            {
                "id": "TTVj22i3",
                "name": "Rambutan",
                "slug": "rambutan",
            },
            {
                "id": "mXkdeX0J",
                "name": "Mangosteen",
                "slug": "mangosteen",
            },
            {
                "id": "7SSmAg79",
                "name": "Santol",
                "slug": "santol",
            },
            {
                "id": "c75b4Wzh",
                "name": "Star Apple (Kaimito)",
                "slug": "star-apple",
            },
            {
                "id": "E2LxxFYC",
                "name": "Soursop (Guyabano)",
                "slug": "soursop",
            },
            {
                "id": "qwk577Iw",
                "name": "Sugar Apple (Atis)",
                "slug": "sugar-apple",
            },
            {
                "id": "10HnG4KV",
                "name": "Java Plum (Duhat)",
                "slug": "java-plum",
            },
            {
                "id": "KwcbidTS",
                "name": "Spanish Plum (Siniguelas)",
                "slug": "spanish-plum",
            },
            {
                "id": "blR-JUH3",
                "name": "Starfruit (Balimbing)",
                "slug": "starfruit",
            },
            {
                "id": "vagAOQlG",
                "name": "Bilimbi (Kamias)",
                "slug": "bilimbi",
            },
            {
                "id": "hYnw4YDM",
                "name": "Tamarind",
                "slug": "tamarind",
            },
            {
                "id": "uetkh55w",
                "name": "Passion Fruit",
                "slug": "passion-fruit",
            },
            {
                "id": "Vyjgel17",
                "name": "Strawberry",
                "slug": "strawberry",
            },
            {
                "id": "gKvYHGin",
                "name": "Grapes",
                "slug": "grapes",
            },
            {
                "id": "PIN56qkp",
                "name": "Mandarin Orange",
                "slug": "mandarin-orange",
            },
            {
                "id": "O0WMS0au",
                "name": "Sweet Orange",
                "slug": "sweet-orange",
            },
            {
                "id": "re44nj7T",
                "name": "Java Apple (Macopa)",
                "slug": "java-apple",
            },
        ],
    },
    {
        "id": "RlHz3qlk",
        "name": "Root Crops and Tubers",
        "slug": "root-crops-and-tubers",
        "children": [
            {
                "id": "u_EVt7oE",
                "name": "Sweet Potato",
                "slug": "sweet-potato",
            },
            {
                "id": "F_t1LEgh",
                "name": "Cassava",
                "slug": "cassava",
            },
            {
                "id": "YDC1mohp",
                "name": "Taro",
                "slug": "taro",
            },
            {
                "id": "2Ysbw7lA",
                "name": "Purple Yam (Ube)",
                "slug": "purple-yam",
            },
            {
                "id": "nI4dOg4P",
                "name": "Yam (Tugi)",
                "slug": "yam",
            },
            {
                "id": "_VFVx4A1",
                "name": "Arrowroot (Uraro)",
                "slug": "arrowroot",
            },
            {
                "id": "4U9ro2R8",
                "name": "Jicama (Singkamas)",
                "slug": "jicama",
            },
            {
                "id": "Z-RPrNrq",
                "name": "Potato",
                "slug": "potato",
            },
            {
                "id": "AEoY-zg4",
                "name": "Water Chestnut (Apulid)",
                "slug": "water-chestnut",
            },
        ],
    },
    {
        "id": "XWEFfe0e",
        "name": "Grains and Cereals",
        "slug": "grains-and-cereals",
        "children": [
            {
                "id": "RFY8FZGJ",
                "name": "Rice",
                "slug": "rice",
            },
            {
                "id": "TsFHgl6Z",
                "name": "Corn",
                "slug": "corn",
            },
            {
                "id": "PWcpTkZc",
                "name": "Glutinous Rice",
                "slug": "glutinous-rice",
            },
            {
                "id": "LCtX9Hi1",
                "name": "Brown Rice",
                "slug": "brown-rice",
            },
            {
                "id": "q3tf7ZC-",
                "name": "Red Rice",
                "slug": "red-rice",
            },
            {
                "id": "yJUE-U_H",
                "name": "Black Rice",
                "slug": "black-rice",
            },
            {
                "id": "ukyLH3F3",
                "name": "White Corn",
                "slug": "white-corn",
            },
            {
                "id": "xFmAL2ey",
                "name": "Yellow Corn",
                "slug": "yellow-corn",
            },
            {
                "id": "_6bFnf01",
                "name": "Sweet Corn",
                "slug": "sweet-corn",
            },
            {
                "id": "BcEiUzIu",
                "name": "Corn Grits",
                "slug": "corn-grits",
            },
            {
                "id": "9y9ksB0l",
                "name": "Sorghum",
                "slug": "sorghum",
            },
            {
                "id": "5v-gOS16",
                "name": "Millet",
                "slug": "millet",
            },
            {
                "id": "t8DV5OPC",
                "name": "Wheat",
                "slug": "wheat",
            },
            {
                "id": "-MiTGUXh",
                "name": "Oats",
                "slug": "oats",
            },
            {
                "id": "7y4CCpZu",
                "name": "Barley",
                "slug": "barley",
            },
            {
                "id": "15IJjkFy",
                "name": "Paddy Rice (Palay)",
                "slug": "paddy-rice",
            },
        ],
    },
    {
        "id": "LdbnPZ1Z",
        "name": "Legumes and Beans",
        "slug": "legumes-and-beans",
        "children": [
            {
                "id": "-foVy354",
                "name": "Mung Bean",
                "slug": "mung-bean",
            },
            {
                "id": "GoaOHUj1",
                "name": "Soybean",
                "slug": "soybean",
            },
            {
                "id": "miA5v1-q",
                "name": "Cowpea (Paayap)",
                "slug": "cowpea",
            },
            {
                "id": "wCA7NcHF",
                "name": "Pigeon Pea (Kadyos)",
                "slug": "pigeon-pea",
            },
            {
                "id": "Rpp3Y0v1",
                "name": "Chickpea (Garbansos)",
                "slug": "chickpea",
            },
            {
                "id": "6mXqGiSq",
                "name": "Kidney Bean",
                "slug": "kidney-bean",
            },
            {
                "id": "MPSdt51_",
                "name": "Black Bean",
                "slug": "black-bean",
            },
        ],
    },
    {
        "id": "cl1vMkXn",
        "name": "Nuts and Seeds",
        "slug": "nuts-and-seeds",
        "children": [
            {
                "id": "LSZeksJn",
                "name": "Peanut",
                "slug": "peanut",
            },
            {
                "id": "WuaJy9dH",
                "name": "Cashew",
                "slug": "cashew",
            },
            {
                "id": "gUZSaDqf",
                "name": "Pili Nut (Pili)",
                "slug": "pili-nut",
            },
            {
                "id": "UM6aBQzK",
                "name": "Sesame Seeds",
                "slug": "sesame-seeds",
            },
            {
                "id": "_2Xxcpmj",
                "name": "Sunflower Seeds",
                "slug": "sunflower-seeds",
            },
            {
                "id": "zhJZHNRs",
                "name": "Pumpkin Seeds",
                "slug": "pumpkin-seeds",
            },
        ],
    },
    {
        "id": "yA-VzeBa",
        "name": "Herbs and Spices",
        "slug": "herbs-and-spices",
        "children": [
            {
                "id": "9qAK0oik",
                "name": "Garlic",
                "slug": "garlic",
            },
            {
                "id": "I7zkiXA2",
                "name": "Onion",
                "slug": "onion",
            },
            {
                "id": "qXJpTJ49",
                "name": "Shallot",
                "slug": "shallot",
            },
            {
                "id": "eao3XzQo",
                "name": "Ginger",
                "slug": "ginger",
            },
            {
                "id": "YRAXmoQO",
                "name": "Turmeric",
                "slug": "turmeric",
            },
            {
                "id": "MIW_E4Ju",
                "name": "Lemongrass",
                "slug": "lemongrass",
            },
            {
                "id": "BIguSleh",
                "name": "Pandan",
                "slug": "pandan",
            },
            {
                "id": "FzKRxoLf",
                "name": "Basil",
                "slug": "basil",
            },
            {
                "id": "nqPfgegW",
                "name": "Mint",
                "slug": "mint",
            },
            {
                "id": "jtx-UVo7",
                "name": "Oregano",
                "slug": "oregano",
            },
            {
                "id": "ESQu_nAw",
                "name": "Thyme",
                "slug": "thyme",
            },
            {
                "id": "e8lou0hm",
                "name": "Rosemary",
                "slug": "rosemary",
            },
            {
                "id": "8kOqzNuY",
                "name": "Parsley",
                "slug": "parsley",
            },
            {
                "id": "_y_s13n9",
                "name": "Coriander",
                "slug": "coriander",
            },
            {
                "id": "ZSUjWMa9",
                "name": "Bay Leaf",
                "slug": "bay-leaf",
            },
            {
                "id": "ucaPw7Pm",
                "name": "Black Pepper",
                "slug": "black-pepper",
            },
            {
                "id": "exeNjxe6",
                "name": "Annatto (Atsuete)",
                "slug": "annatto",
            },
            {
                "id": "jwA5WHiu",
                "name": "Safflower (Kasubha)",
                "slug": "safflower",
            },
            {
                "id": "TP2BTAxB",
                "name": "Galangal (Langkawas)",
                "slug": "galangal",
            },
        ],
    },
    {
        "id": "tQDEHIuf",
        "name": "Mushrooms",
        "slug": "mushrooms",
        "children": [
            {
                "id": "-PUg6oAE",
                "name": "Oyster Mushroom",
                "slug": "oyster-mushroom",
            },
            {
                "id": "eHSf8X28",
                "name": "Button Mushroom",
                "slug": "button-mushroom",
            },
            {
                "id": "HYpDHjci",
                "name": "Straw Mushroom",
                "slug": "straw-mushroom",
            },
            {
                "id": "EN49XgNQ",
                "name": "Shiitake",
                "slug": "shiitake",
            },
            {
                "id": "f9Lawqkx",
                "name": "Milky Mushroom",
                "slug": "milky-mushroom",
            },
        ],
    },
    {
        "id": "LtYiFpdj",
        "name": "Meat",
        "slug": "meat",
        "children": [
            {
                "id": "GCsjta7A",
                "name": "Pork",
                "slug": "pork",
            },
            {
                "id": "_uwMMlwi",
                "name": "Beef",
                "slug": "beef",
            },
            {
                "id": "mJwTU49W",
                "name": "Carabao Meat",
                "slug": "carabao-meat",
            },
            {
                "id": "VWI0Ip8a",
                "name": "Goat Meat",
                "slug": "goat-meat",
            },
            {
                "id": "uGpcwU3b",
                "name": "Pork Belly",
                "slug": "pork-belly",
            },
            {
                "id": "4_HywBEf",
                "name": "Pork Chop",
                "slug": "pork-chop",
            },
            {
                "id": "UUX2Prft",
                "name": "Pork Shoulder",
                "slug": "pork-shoulder",
            },
            {
                "id": "xTV6bk0D",
                "name": "Pork Head",
                "slug": "pork-head",
            },
            {
                "id": "79kJ0bao",
                "name": "Beef Brisket",
                "slug": "beef-brisket",
            },
            {
                "id": "1KaN9Dvu",
                "name": "Beef Chuck",
                "slug": "beef-chuck",
            },
            {
                "id": "ONac8K4l",
                "name": "Beef Loin",
                "slug": "beef-loin",
            },
            {
                "id": "q7CiabOy",
                "name": "Beef Rib Eye",
                "slug": "beef-rib-eye",
            },
            {
                "id": "vhCK6kIM",
                "name": "Beef Flank",
                "slug": "beef-flank",
            },
            {
                "id": "x9GbCDoJ",
                "name": "Beef Tongue",
                "slug": "beef-tongue",
            },
            {
                "id": "utBm7FoL",
                "name": "Offal and Variety Meats (Lamang-loob)",
                "slug": "offal-and-variety-meats",
            },
        ],
    },
    {
        "id": "NkEkT-r7",
        "name": "Poultry",
        "slug": "poultry",
        "children": [
            {
                "id": "FNNLsUi9",
                "name": "Whole Chicken",
                "slug": "whole-chicken",
            },
            {
                "id": "i8JjXKLd",
                "name": "Chicken Breast",
                "slug": "chicken-breast",
            },
            {
                "id": "BUZPMWRL",
                "name": "Chicken Drumstick",
                "slug": "chicken-drumstick",
            },
            {
                "id": "iyJi4BJJ",
                "name": "Chicken Wings",
                "slug": "chicken-wings",
            },
            {
                "id": "UPzc5r_g",
                "name": "Chicken Feet",
                "slug": "chicken-feet",
            },
            {
                "id": "4NXKbdVx",
                "name": "Native Chicken",
                "slug": "native-chicken",
            },
            {
                "id": "_0fMBq_g",
                "name": "Duck Meat",
                "slug": "duck-meat",
            },
            {
                "id": "YbB0dxS7",
                "name": "Turkey",
                "slug": "turkey",
            },
            {
                "id": "g8McHeSC",
                "name": "Quail",
                "slug": "quail",
            },
        ],
    },
    {
        "id": "O9OD9BcG",
        "name": "Eggs",
        "slug": "eggs",
        "children": [
            {
                "id": "y0UoG5Hm",
                "name": "Chicken Egg",
                "slug": "chicken-egg",
            },
            {
                "id": "kO9IYAc6",
                "name": "Duck Egg",
                "slug": "duck-egg",
            },
            {
                "id": "2tq7XONM",
                "name": "Quail Egg",
                "slug": "quail-egg",
            },
            {
                "id": "6xZKPr7B",
                "name": "Salted Duck Egg",
                "slug": "salted-duck-egg",
            },
            {
                "id": "-v_o10m0",
                "name": "Balut",
                "slug": "balut",
            },
        ],
    },
    {
        "id": "sE5xyFG8",
        "name": "Fish",
        "slug": "fish",
        "children": [
            {
                "id": "NVNkldBa",
                "name": "Milkfish (Bangus)",
                "slug": "milkfish",
            },
            {
                "id": "Fu1x6ZaU",
                "name": "Tilapia",
                "slug": "tilapia",
            },
            {
                "id": "W4IXLQnb",
                "name": "Round Scad (Galunggong)",
                "slug": "round-scad",
            },
            {
                "id": "GavWMhAs",
                "name": "Indian Mackerel (Alumahan)",
                "slug": "indian-mackerel",
            },
            {
                "id": "VASPnbTK",
                "name": "Yellowfin Tuna (Tambakol)",
                "slug": "yellowfin-tuna",
            },
            {
                "id": "7a9URIdW",
                "name": "Spanish Mackerel (Tanigue)",
                "slug": "spanish-mackerel",
            },
            {
                "id": "BG74bNwj",
                "name": "Grouper (Lapu-lapu)",
                "slug": "grouper",
            },
            {
                "id": "E5KltWGS",
                "name": "Red Snapper (Maya-maya)",
                "slug": "red-snapper",
            },
            {
                "id": "L0SQBZai",
                "name": "Pompano (Pampano)",
                "slug": "pompano",
            },
            {
                "id": "NMGC5GMe",
                "name": "Anchovy",
                "slug": "anchovy",
            },
            {
                "id": "GWAzoDVu",
                "name": "Sardine",
                "slug": "sardine",
            },
            {
                "id": "R6dwV7UD",
                "name": "Moonfish (Hiwas)",
                "slug": "moonfish",
            },
            {
                "id": "8UJQ7vMX",
                "name": "Catfish",
                "slug": "catfish",
            },
            {
                "id": "oPwGaOg-",
                "name": "Mudfish (Dalag)",
                "slug": "mudfish",
            },
            {
                "id": "XeObmARz",
                "name": "Barramundi (Apahap)",
                "slug": "barramundi",
            },
            {
                "id": "VWh9DAo-",
                "name": "Rabbitfish (Danggit)",
                "slug": "rabbitfish",
            },
            {
                "id": "0YMlB37X",
                "name": "Salmon",
                "slug": "salmon",
            },
            {
                "id": "ewotTprN",
                "name": "Cream Dory",
                "slug": "cream-dory",
            },
            {
                "id": "0Vfaob7z",
                "name": "Threadfin Bream (Bisugo)",
                "slug": "threadfin-bream",
            },
            {
                "id": "x3M5mt4i",
                "name": "Croaker (Alakaak)",
                "slug": "croaker",
            },
            {
                "id": "W9phywid",
                "name": "Mullet (Banak)",
                "slug": "mullet",
            },
            {
                "id": "IlGG19cW",
                "name": "Beltfish (Espada)",
                "slug": "beltfish",
            },
            {
                "id": "xIAe78Rw",
                "name": "Marlin (Malasugi)",
                "slug": "marlin",
            },
            {
                "id": "VaqGPRpz",
                "name": "Mahi-mahi (Dorado)",
                "slug": "mahi-mahi",
            },
        ],
    },
    {
        "id": "rOdKMO3N",
        "name": "Shellfish and Crustaceans",
        "slug": "shellfish-and-crustaceans",
        "children": [
            {
                "id": "1WGyNCo4",
                "name": "Shrimp",
                "slug": "shrimp",
            },
            {
                "id": "8p4uuOu4",
                "name": "Prawn",
                "slug": "prawn",
            },
            {
                "id": "8UgWuaff",
                "name": "Mud Crab (Alimango)",
                "slug": "mud-crab",
            },
            {
                "id": "GP097huM",
                "name": "Blue Crab (Alimasag)",
                "slug": "blue-crab",
            },
            {
                "id": "JOOF9EJQ",
                "name": "Lobster",
                "slug": "lobster",
            },
            {
                "id": "pp4gaszP",
                "name": "Squid",
                "slug": "squid",
            },
            {
                "id": "NVtX1QS_",
                "name": "Cuttlefish",
                "slug": "cuttlefish",
            },
            {
                "id": "dxjb6lxo",
                "name": "Octopus",
                "slug": "octopus",
            },
            {
                "id": "ydvFW5sM",
                "name": "Green Mussel (Tahong)",
                "slug": "green-mussel",
            },
            {
                "id": "25GSQLH6",
                "name": "Oyster",
                "slug": "oyster",
            },
            {
                "id": "UgQfERYn",
                "name": "Clam",
                "slug": "clam",
            },
            {
                "id": "md3lMZKd",
                "name": "Scallop",
                "slug": "scallop",
            },
            {
                "id": "1TmjFGYJ",
                "name": "Snail",
                "slug": "snail",
            },
            {
                "id": "KMPw51Er",
                "name": "Abalone",
                "slug": "abalone",
            },
        ],
    },
    {
        "id": "JKyXRHah",
        "name": "Dried and Processed Seafood",
        "slug": "dried-and-processed-seafood",
        "children": [
            {
                "id": "ngzBZ-T6",
                "name": "Dried Fish",
                "slug": "dried-fish",
            },
            {
                "id": "UQrw_LTq",
                "name": "Smoked Fish",
                "slug": "smoked-fish",
            },
            {
                "id": "b4vO-_7-",
                "name": "Dried Anchovy",
                "slug": "dried-anchovy",
            },
            {
                "id": "Xwvwimgh",
                "name": "Dried Shrimp",
                "slug": "dried-shrimp",
            },
            {
                "id": "27hGdOrD",
                "name": "Fish Sauce",
                "slug": "fish-sauce",
            },
            {
                "id": "wGzFlqHS",
                "name": "Shrimp Paste",
                "slug": "shrimp-paste",
            },
            {
                "id": "N5ETPYIB",
                "name": "Dried Squid",
                "slug": "dried-squid",
            },
        ],
    },
    {
        "id": "ShKHokt2",
        "name": "Animal Feed",
        "slug": "animal-feed",
        "children": [
            {
                "id": "y2TielTy",
                "name": "Rice Bran (Darak)",
                "slug": "rice-bran",
            },
            {
                "id": "5JkzUGhS",
                "name": "Corn Bran (Darak ng Mais)",
                "slug": "corn-bran",
            },
            {
                "id": "AZ9kunSI",
                "name": "Copra Meal (Sapal ng Niyog)",
                "slug": "copra-meal",
            },
            {
                "id": "i83FgquZ",
                "name": "Soybean Meal (Sapal ng Soya)",
                "slug": "soybean-meal",
            },
            {
                "id": "49DK7k6t",
                "name": "Fish Meal (Giniling na Isda)",
                "slug": "fish-meal",
            },
            {
                "id": "hgvDGJEH",
                "name": "Molasses",
                "slug": "molasses",
            },
            {
                "id": "VVzaWzLQ",
                "name": "Pollard",
                "slug": "pollard",
            },
            {
                "id": "WnGc3LdM",
                "name": "Distillers Dried Grains",
                "slug": "distillers-dried-grains",
            },
            {
                "id": "enRR0wSv",
                "name": "Poultry Feed",
                "slug": "poultry-feed",
            },
            {
                "id": "eJMfDwho",
                "name": "Swine Feed",
                "slug": "swine-feed",
            },
            {
                "id": "Djt0QspR",
                "name": "Cattle Feed",
                "slug": "cattle-feed",
            },
            {
                "id": "qpSNqrnu",
                "name": "Fish Feed",
                "slug": "fish-feed",
            },
            {
                "id": "rqpz3k4B",
                "name": "Mineral Premix",
                "slug": "mineral-premix",
            },
        ],
    },
    {
        "id": "HNlwE31S",
        "name": "Seeds and Planting Material",
        "slug": "seeds-and-planting-material",
        "children": [
            {
                "id": "J-sqVfBH",
                "name": "Rice Seeds",
                "slug": "rice-seeds",
            },
            {
                "id": "TdP62RKr",
                "name": "Corn Seeds",
                "slug": "corn-seeds",
            },
            {
                "id": "H3lkwnCx",
                "name": "Vegetable Seeds",
                "slug": "vegetable-seeds",
            },
            {
                "id": "WK7HY4l5",
                "name": "Legume Seeds",
                "slug": "legume-seeds",
            },
            {
                "id": "-VnVYFdP",
                "name": "Fruit Tree Seedlings",
                "slug": "fruit-tree-seedlings",
            },
            {
                "id": "fXhVqNwS",
                "name": "Coconut Seedlings",
                "slug": "coconut-seedlings",
            },
            {
                "id": "f6SJHSiy",
                "name": "Cassava Planting Material",
                "slug": "cassava-planting-material",
            },
            {
                "id": "o5vJ5cb3",
                "name": "Banana Suckers (Suhay ng Saging)",
                "slug": "banana-suckers",
            },
        ],
    },
    {
        "id": "MqO_CXtH",
        "name": "Farm Inputs",
        "slug": "farm-inputs",
        "children": [
            {
                "id": "VKGoO1pV",
                "name": "Organic Fertilizer",
                "slug": "organic-fertilizer",
            },
            {
                "id": "PtJIkTBe",
                "name": "Vermicast",
                "slug": "vermicast",
            },
            {
                "id": "aZhe4Zan",
                "name": "Compost",
                "slug": "compost",
            },
            {
                "id": "F4ORBm4v",
                "name": "Soil Mix",
                "slug": "soil-mix",
            },
            {
                "id": "ZkosjZ3f",
                "name": "Mulch",
                "slug": "mulch",
            },
            {
                "id": "vqRlsg2L",
                "name": "Rice Hull (Ipa)",
                "slug": "rice-hull",
            },
            {
                "id": "95u0m2JD",
                "name": "Coconut Coir (Bunot ng Niyog)",
                "slug": "coconut-coir",
            },
        ],
    },
    {
        "id": "3Q5Hee0v",
        "name": "Processed Farm Products",
        "slug": "processed-farm-products",
        "children": [
            {
                "id": "oCboDKKc",
                "name": "Copra",
                "slug": "copra",
            },
            {
                "id": "t8ordWvS",
                "name": "Virgin Coconut Oil",
                "slug": "virgin-coconut-oil",
            },
            {
                "id": "Do9lAmk7",
                "name": "Muscovado Sugar",
                "slug": "muscovado-sugar",
            },
            {
                "id": "2oxidfV-",
                "name": "Refined Sugar",
                "slug": "refined-sugar",
            },
            {
                "id": "LVSvCGie",
                "name": "Cane Vinegar",
                "slug": "cane-vinegar",
            },
            {
                "id": "sI9THCbF",
                "name": "Cacao Tablea",
                "slug": "cacao-tablea",
            },
            {
                "id": "3PflCOlm",
                "name": "Native Coffee",
                "slug": "native-coffee",
            },
            {
                "id": "4jHmYq4d",
                "name": "Peanut Butter",
                "slug": "peanut-butter",
            },
        ],
    },
    {
        "id": "BLnO9r_J",
        "name": "Honey and Bee Products",
        "slug": "honey-and-bee-products",
        "children": [
            {
                "id": "4HcrpguV",
                "name": "Honey",
                "slug": "honey",
            },
            {
                "id": "xZjGDKJ2",
                "name": "Beeswax",
                "slug": "beeswax",
            },
            {
                "id": "WGvZxmCQ",
                "name": "Bee Pollen",
                "slug": "bee-pollen",
            },
            {
                "id": "Q93fFaR7",
                "name": "Propolis",
                "slug": "propolis",
            },
        ],
    },
]


def iter_categories():
    """Yield ``(parent, child)`` pairs; ``child`` is None for a parent."""

    for parent in CATEGORY_TREE:
        yield parent, None
        for child in parent["children"]:
            yield parent, child

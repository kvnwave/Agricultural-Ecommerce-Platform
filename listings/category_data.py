"""Seed taxonomy of goods farmers sell in Philippine wet markets.

The tree is two levels deep: a parent category (for example
"Vegetables (Gulay)") and its subcategories ("Tomato (Kamatis)",
"Okra"). Names are English with the common Tagalog counterpart in
parentheses where local buyers and farmers use it. Slugs stay English
and globally unique, and every category carries a hardcoded URL-safe
public ID so its URL never depends on the slug or the database primary
key.

This module is input to ``0009_seed_category_tree``; the existing
seed migration convention in this project is a data migration, so
changes to the taxonomy need their own migration instead of editing
this list in place. The id and slug values are frozen here so a
rebuild from an empty database seeds the same identifiers.
"""

CATEGORY_TREE = [
    {
        "id": "rmA0EMho",
        "name": "Vegetables (Gulay)",
        "slug": "vegetables",
        "children": [
            {
                "id": "gz2lUkTr",
                "name": "Tomato (Kamatis)",
                "slug": "tomato",
            },
            {
                "id": "gANowTlM",
                "name": "Eggplant (Talong)",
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
                "name": "Squash (Kalabasa)",
                "slug": "squash",
            },
            {
                "id": "riIzYsny",
                "name": "Chayote (Sayote)",
                "slug": "chayote",
            },
            {
                "id": "KAbgD8I1",
                "name": "Cucumber (Pipino)",
                "slug": "cucumber",
            },
            {
                "id": "BsLmSrhr",
                "name": "Radish (Labanos)",
                "slug": "radish",
            },
            {
                "id": "ujyaEFJt",
                "name": "Carrot (Karot)",
                "slug": "carrot",
            },
            {
                "id": "llPYRHZ_",
                "name": "Cabbage (Repolyo)",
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
                "name": "Lettuce (Letsugas)",
                "slug": "lettuce",
            },
            {
                "id": "CKglZCQr",
                "name": "Broccoli (Brokoli)",
                "slug": "broccoli",
            },
            {
                "id": "azZE0bj9",
                "name": "Cauliflower (Kuliplor)",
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
                "name": "Garden Peas (Gisantes)",
                "slug": "garden-peas",
            },
            {
                "id": "zLJactIi",
                "name": "Bell Pepper (Siling Bilog)",
                "slug": "bell-pepper",
            },
            {
                "id": "LitDY2SN",
                "name": "Chili Pepper (Sili)",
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
                "name": "Bamboo Shoots (Labong)",
                "slug": "bamboo-shoots",
            },
            {
                "id": "ta_rS3nB",
                "name": "Banana Blossom (Bulaklak ng Saging)",
                "slug": "banana-blossom",
            },
            {
                "id": "JcC8K4t0",
                "name": "Bean Sprouts (Togue)",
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
                "name": "Spring Onion (Dahon ng Sibuyas)",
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
                "name": "Sweet Potato Tops (Talbos ng Kamote)",
                "slug": "sweet-potato-tops",
            },
            {
                "id": "w3p2ry7N",
                "name": "Cassava Leaves (Dahon ng Kamoteng Kahoy)",
                "slug": "cassava-leaves",
            },
        ],
    },
    {
        "id": "8lunTRVU",
        "name": "Fruits (Prutas)",
        "slug": "fruits",
        "children": [
            {
                "id": "a_CJH0Zr",
                "name": "Banana (Saging)",
                "slug": "banana",
            },
            {
                "id": "q25csY_D",
                "name": "Mango (Mangga)",
                "slug": "mango",
            },
            {
                "id": "ma5knINp",
                "name": "Coconut (Niyog)",
                "slug": "coconut",
            },
            {
                "id": "7LN0bxeq",
                "name": "Pineapple (Pinya)",
                "slug": "pineapple",
            },
            {
                "id": "hkHhYUFA",
                "name": "Papaya",
                "slug": "papaya",
            },
            {
                "id": "wqQ6zfpb",
                "name": "Watermelon (Pakwan)",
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
                "name": "Pomelo (Suha)",
                "slug": "pomelo",
            },
            {
                "id": "bpZ81qVD",
                "name": "Guava (Bayabas)",
                "slug": "guava",
            },
            {
                "id": "zGhIEE3e",
                "name": "Avocado (Abokado)",
                "slug": "avocado",
            },
            {
                "id": "_gZWz3Yf",
                "name": "Red Dragon Fruit",
                "slug": "red-dragon-fruit",
            },
            {
                "id": "ENAJzv_r",
                "name": "Jackfruit (Langka)",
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
                "name": "Tamarind (Sampalok)",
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
                "name": "Grapes (Ubas)",
                "slug": "grapes",
            },
            {
                "id": "PIN56qkp",
                "name": "Mandarin Orange (Dalanghita)",
                "slug": "mandarin-orange",
            },
            {
                "id": "O0WMS0au",
                "name": "Sweet Orange (Kahel)",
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
        "name": "Root Crops and Tubers (Lamang-ugat)",
        "slug": "root-crops-and-tubers",
        "children": [
            {
                "id": "u_EVt7oE",
                "name": "Sweet Potato (Kamote)",
                "slug": "sweet-potato",
            },
            {
                "id": "F_t1LEgh",
                "name": "Cassava (Kamoteng Kahoy)",
                "slug": "cassava",
            },
            {
                "id": "YDC1mohp",
                "name": "Taro (Gabi)",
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
                "name": "Potato (Patatas)",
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
        "name": "Grains and Cereals (Butil)",
        "slug": "grains-and-cereals",
        "children": [
            {
                "id": "RFY8FZGJ",
                "name": "Rice (Bigas)",
                "slug": "rice",
            },
            {
                "id": "TsFHgl6Z",
                "name": "Corn (Mais)",
                "slug": "corn",
            },
            {
                "id": "PWcpTkZc",
                "name": "Glutinous Rice (Malagkit)",
                "slug": "glutinous-rice",
            },
            {
                "id": "LCtX9Hi1",
                "name": "Brown Rice (Kayumangging Bigas)",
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
                "name": "White Corn (Mais na Puti)",
                "slug": "white-corn",
            },
            {
                "id": "xFmAL2ey",
                "name": "Yellow Corn (Mais na Dilaw)",
                "slug": "yellow-corn",
            },
            {
                "id": "_6bFnf01",
                "name": "Sweet Corn (Mais na Matamis)",
                "slug": "sweet-corn",
            },
            {
                "id": "BcEiUzIu",
                "name": "Corn Grits (Giniling na Mais)",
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
                "name": "Wheat (Trigo)",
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
        "name": "Legumes and Beans (Munggo at Patani)",
        "slug": "legumes-and-beans",
        "children": [
            {
                "id": "-foVy354",
                "name": "Mung Bean (Munggo)",
                "slug": "mung-bean",
            },
            {
                "id": "GoaOHUj1",
                "name": "Soybean (Soya)",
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
                "name": "Kidney Bean (Habichuelas)",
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
        "name": "Nuts and Seeds (Mani at Binhi)",
        "slug": "nuts-and-seeds",
        "children": [
            {
                "id": "LSZeksJn",
                "name": "Peanut (Mani)",
                "slug": "peanut",
            },
            {
                "id": "WuaJy9dH",
                "name": "Cashew (Kasuy)",
                "slug": "cashew",
            },
            {
                "id": "gUZSaDqf",
                "name": "Pili Nut (Pili)",
                "slug": "pili-nut",
            },
            {
                "id": "UM6aBQzK",
                "name": "Sesame Seeds (Linga)",
                "slug": "sesame-seeds",
            },
            {
                "id": "_2Xxcpmj",
                "name": "Sunflower Seeds (Buto ng Mirasol)",
                "slug": "sunflower-seeds",
            },
            {
                "id": "zhJZHNRs",
                "name": "Pumpkin Seeds (Buto ng Kalabasa)",
                "slug": "pumpkin-seeds",
            },
        ],
    },
    {
        "id": "yA-VzeBa",
        "name": "Herbs and Spices (Yerba at Pampalasa)",
        "slug": "herbs-and-spices",
        "children": [
            {
                "id": "9qAK0oik",
                "name": "Garlic (Bawang)",
                "slug": "garlic",
            },
            {
                "id": "I7zkiXA2",
                "name": "Onion (Sibuyas)",
                "slug": "onion",
            },
            {
                "id": "qXJpTJ49",
                "name": "Shallot (Sibuyas Tagalog)",
                "slug": "shallot",
            },
            {
                "id": "eao3XzQo",
                "name": "Ginger (Luya)",
                "slug": "ginger",
            },
            {
                "id": "YRAXmoQO",
                "name": "Turmeric (Luyang Dilaw)",
                "slug": "turmeric",
            },
            {
                "id": "MIW_E4Ju",
                "name": "Lemongrass (Tanglad)",
                "slug": "lemongrass",
            },
            {
                "id": "BIguSleh",
                "name": "Pandan",
                "slug": "pandan",
            },
            {
                "id": "FzKRxoLf",
                "name": "Basil (Balanoy)",
                "slug": "basil",
            },
            {
                "id": "nqPfgegW",
                "name": "Mint (Yerba Buena)",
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
                "name": "Parsley (Perehil)",
                "slug": "parsley",
            },
            {
                "id": "_y_s13n9",
                "name": "Coriander (Wansoy)",
                "slug": "coriander",
            },
            {
                "id": "ZSUjWMa9",
                "name": "Bay Leaf (Laurel)",
                "slug": "bay-leaf",
            },
            {
                "id": "ucaPw7Pm",
                "name": "Black Pepper (Paminta)",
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
        "name": "Mushrooms (Kabute)",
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
        "name": "Meat (Karne)",
        "slug": "meat",
        "children": [
            {
                "id": "GCsjta7A",
                "name": "Pork (Baboy)",
                "slug": "pork",
            },
            {
                "id": "_uwMMlwi",
                "name": "Beef (Baka)",
                "slug": "beef",
            },
            {
                "id": "mJwTU49W",
                "name": "Carabao Meat (Karne ng Kalabaw)",
                "slug": "carabao-meat",
            },
            {
                "id": "VWI0Ip8a",
                "name": "Goat Meat (Karne ng Kambing)",
                "slug": "goat-meat",
            },
            {
                "id": "uGpcwU3b",
                "name": "Pork Belly (Liempo)",
                "slug": "pork-belly",
            },
            {
                "id": "4_HywBEf",
                "name": "Pork Chop",
                "slug": "pork-chop",
            },
            {
                "id": "UUX2Prft",
                "name": "Pork Shoulder (Kasim)",
                "slug": "pork-shoulder",
            },
            {
                "id": "xTV6bk0D",
                "name": "Pork Head (Ulo ng Baboy)",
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
                "name": "Beef Loin (Lomo)",
                "slug": "beef-loin",
            },
            {
                "id": "q7CiabOy",
                "name": "Beef Rib Eye",
                "slug": "beef-rib-eye",
            },
            {
                "id": "vhCK6kIM",
                "name": "Beef Flank (Tagiliran)",
                "slug": "beef-flank",
            },
            {
                "id": "x9GbCDoJ",
                "name": "Beef Tongue (Dila ng Baka)",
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
        "name": "Poultry (Manok)",
        "slug": "poultry",
        "children": [
            {
                "id": "FNNLsUi9",
                "name": "Whole Chicken (Buong Manok)",
                "slug": "whole-chicken",
            },
            {
                "id": "i8JjXKLd",
                "name": "Chicken Breast (Pecho)",
                "slug": "chicken-breast",
            },
            {
                "id": "BUZPMWRL",
                "name": "Chicken Drumstick (Hita)",
                "slug": "chicken-drumstick",
            },
            {
                "id": "iyJi4BJJ",
                "name": "Chicken Wings (Pakpak)",
                "slug": "chicken-wings",
            },
            {
                "id": "UPzc5r_g",
                "name": "Chicken Feet (Pa-a)",
                "slug": "chicken-feet",
            },
            {
                "id": "4NXKbdVx",
                "name": "Native Chicken",
                "slug": "native-chicken",
            },
            {
                "id": "_0fMBq_g",
                "name": "Duck Meat (Karne ng Itik)",
                "slug": "duck-meat",
            },
            {
                "id": "YbB0dxS7",
                "name": "Turkey (Pabo)",
                "slug": "turkey",
            },
            {
                "id": "g8McHeSC",
                "name": "Quail (Pugo)",
                "slug": "quail",
            },
        ],
    },
    {
        "id": "O9OD9BcG",
        "name": "Eggs (Itlog)",
        "slug": "eggs",
        "children": [
            {
                "id": "y0UoG5Hm",
                "name": "Chicken Egg (Itlog ng Manok)",
                "slug": "chicken-egg",
            },
            {
                "id": "kO9IYAc6",
                "name": "Duck Egg (Itlog ng Itik)",
                "slug": "duck-egg",
            },
            {
                "id": "2tq7XONM",
                "name": "Quail Egg (Itlog ng Pugo)",
                "slug": "quail-egg",
            },
            {
                "id": "6xZKPr7B",
                "name": "Salted Duck Egg (Itlog na Maalat)",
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
        "name": "Fish (Isda)",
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
                "name": "Anchovy (Dilis)",
                "slug": "anchovy",
            },
            {
                "id": "GWAzoDVu",
                "name": "Sardine (Tamban)",
                "slug": "sardine",
            },
            {
                "id": "R6dwV7UD",
                "name": "Moonfish (Hiwas)",
                "slug": "moonfish",
            },
            {
                "id": "8UJQ7vMX",
                "name": "Catfish (Hito)",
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
        "name": "Shellfish and Crustaceans (Kabibe at Hipon)",
        "slug": "shellfish-and-crustaceans",
        "children": [
            {
                "id": "1WGyNCo4",
                "name": "Shrimp (Hipon)",
                "slug": "shrimp",
            },
            {
                "id": "8p4uuOu4",
                "name": "Prawn (Sugpo)",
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
                "name": "Squid (Pusit)",
                "slug": "squid",
            },
            {
                "id": "NVtX1QS_",
                "name": "Cuttlefish",
                "slug": "cuttlefish",
            },
            {
                "id": "dxjb6lxo",
                "name": "Octopus (Pugita)",
                "slug": "octopus",
            },
            {
                "id": "ydvFW5sM",
                "name": "Green Mussel (Tahong)",
                "slug": "green-mussel",
            },
            {
                "id": "25GSQLH6",
                "name": "Oyster (Talaba)",
                "slug": "oyster",
            },
            {
                "id": "UgQfERYn",
                "name": "Clam (Halaan)",
                "slug": "clam",
            },
            {
                "id": "md3lMZKd",
                "name": "Scallop (Kabibe)",
                "slug": "scallop",
            },
            {
                "id": "1TmjFGYJ",
                "name": "Snail (Kuhol)",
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
        "name": "Dried and Processed Seafood (Tuyo at Pinroseso)",
        "slug": "dried-and-processed-seafood",
        "children": [
            {
                "id": "ngzBZ-T6",
                "name": "Dried Fish (Tuyo)",
                "slug": "dried-fish",
            },
            {
                "id": "UQrw_LTq",
                "name": "Smoked Fish (Tinapa)",
                "slug": "smoked-fish",
            },
            {
                "id": "b4vO-_7-",
                "name": "Dried Anchovy (Tuyong Dilis)",
                "slug": "dried-anchovy",
            },
            {
                "id": "Xwvwimgh",
                "name": "Dried Shrimp (Hibe)",
                "slug": "dried-shrimp",
            },
            {
                "id": "27hGdOrD",
                "name": "Fish Sauce (Patis)",
                "slug": "fish-sauce",
            },
            {
                "id": "wGzFlqHS",
                "name": "Shrimp Paste (Bagoong)",
                "slug": "shrimp-paste",
            },
            {
                "id": "N5ETPYIB",
                "name": "Dried Squid (Tuyong Pusit)",
                "slug": "dried-squid",
            },
        ],
    },
    {
        "id": "ShKHokt2",
        "name": "Animal Feed (Pakain ng Hayop)",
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
                "name": "Molasses (Melasa)",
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
                "name": "Poultry Feed (Pakain ng Manok)",
                "slug": "poultry-feed",
            },
            {
                "id": "eJMfDwho",
                "name": "Swine Feed (Pakain ng Baboy)",
                "slug": "swine-feed",
            },
            {
                "id": "Djt0QspR",
                "name": "Cattle Feed (Pakain ng Baka)",
                "slug": "cattle-feed",
            },
            {
                "id": "qpSNqrnu",
                "name": "Fish Feed (Pakain ng Isda)",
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
        "name": "Seeds and Planting Material (Binhi at Pananim)",
        "slug": "seeds-and-planting-material",
        "children": [
            {
                "id": "J-sqVfBH",
                "name": "Rice Seeds (Binhi ng Palay)",
                "slug": "rice-seeds",
            },
            {
                "id": "TdP62RKr",
                "name": "Corn Seeds (Binhi ng Mais)",
                "slug": "corn-seeds",
            },
            {
                "id": "H3lkwnCx",
                "name": "Vegetable Seeds (Binhi ng Gulay)",
                "slug": "vegetable-seeds",
            },
            {
                "id": "WK7HY4l5",
                "name": "Legume Seeds (Binhi ng Butil)",
                "slug": "legume-seeds",
            },
            {
                "id": "-VnVYFdP",
                "name": "Fruit Tree Seedlings (Punla ng Prutas)",
                "slug": "fruit-tree-seedlings",
            },
            {
                "id": "fXhVqNwS",
                "name": "Coconut Seedlings (Punla ng Niyog)",
                "slug": "coconut-seedlings",
            },
            {
                "id": "f6SJHSiy",
                "name": "Cassava Planting Material (Pananim na Kamoteng Kahoy)",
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
        "name": "Farm Inputs (Gamit sa Bukid)",
        "slug": "farm-inputs",
        "children": [
            {
                "id": "VKGoO1pV",
                "name": "Organic Fertilizer (Patabang Organiko)",
                "slug": "organic-fertilizer",
            },
            {
                "id": "PtJIkTBe",
                "name": "Vermicast",
                "slug": "vermicast",
            },
            {
                "id": "aZhe4Zan",
                "name": "Compost (Kompost)",
                "slug": "compost",
            },
            {
                "id": "F4ORBm4v",
                "name": "Soil Mix (Halong Lupa)",
                "slug": "soil-mix",
            },
            {
                "id": "ZkosjZ3f",
                "name": "Mulch (Panakip na Lupa)",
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
        "name": "Processed Farm Products (Produktong Pinroseso)",
        "slug": "processed-farm-products",
        "children": [
            {
                "id": "oCboDKKc",
                "name": "Copra (Kopra)",
                "slug": "copra",
            },
            {
                "id": "t8ordWvS",
                "name": "Virgin Coconut Oil (Langis ng Niyog)",
                "slug": "virgin-coconut-oil",
            },
            {
                "id": "Do9lAmk7",
                "name": "Muscovado Sugar (Asukal na Muscovado)",
                "slug": "muscovado-sugar",
            },
            {
                "id": "2oxidfV-",
                "name": "Refined Sugar (Asukal na Puti)",
                "slug": "refined-sugar",
            },
            {
                "id": "LVSvCGie",
                "name": "Cane Vinegar (Suka ng Tubo)",
                "slug": "cane-vinegar",
            },
            {
                "id": "sI9THCbF",
                "name": "Cacao Tablea (Tablea ng Kakaw)",
                "slug": "cacao-tablea",
            },
            {
                "id": "3PflCOlm",
                "name": "Native Coffee (Kape)",
                "slug": "native-coffee",
            },
            {
                "id": "4jHmYq4d",
                "name": "Peanut Butter (Mantikilya ng Mani)",
                "slug": "peanut-butter",
            },
        ],
    },
    {
        "id": "BLnO9r_J",
        "name": "Honey and Bee Products (Pulot at Produkto ng Pukyutan)",
        "slug": "honey-and-bee-products",
        "children": [
            {
                "id": "4HcrpguV",
                "name": "Honey (Pulot)",
                "slug": "honey",
            },
            {
                "id": "xZjGDKJ2",
                "name": "Beeswax (Pagkit)",
                "slug": "beeswax",
            },
            {
                "id": "WGvZxmCQ",
                "name": "Bee Pollen (Pollen ng Pukyutan)",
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

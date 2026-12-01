"""Photos for the demo and simulation listings.

A card needs a photograph that matches its title. Two sources, in order:

1. **A real photograph.** The lead image of the produce's Wikipedia article is
   the picture of *that* subject, which a text search does not reliably give
   (searching "native pechay" once returned a plate of spaghetti). The file
   behind it lives on Wikimedia Commons under a free licence, usually
   CC BY or CC BY-SA, so every download is recorded in
   ``listings/data/demo_photo_credits.json`` with its author, licence and file
   page. Non-free files are refused.
2. **A drawn card** — the fallback when the network is unavailable, the
   article has no lead image, or the subject has no article. It carries the
   title on a solid colour, so a card is never empty.

Either way the bytes go through whichever storage backend is configured, so a
clone without Supabase keys writes to ``media/`` and a configured checkout
uploads to the bucket.
"""

import json
import urllib.error
import urllib.parse
import urllib.request
from io import BytesIO
from pathlib import Path

WIKIPEDIA_API = "https://en.wikipedia.org/w/api.php"
COMMONS_API = "https://commons.wikimedia.org/w/api.php"
# Wikimedia asks clients to identify themselves; an anonymous default agent is
# rate-limited and may be refused outright.
USER_AGENT = "agri-marketplace-demo/1.0 (student project)"
CREDITS_PATH = Path(__file__).resolve().parent / "data" / "demo_photo_credits.json"
THUMB_WIDTH = 1200
TIMEOUT = 30
UNUSABLE_LICENCES = {"fair use", "non-free", "non-free fair use"}


def shade(colour, delta):
    """Lighten or darken an RGB triple by ``delta`` per channel."""

    return tuple(max(0, min(255, channel + delta)) for channel in colour)


def photo_bytes(label, colour, note="sample photo"):
    """Return JPEG bytes for a drawn 4:3 card photo carrying ``label``."""

    from PIL import Image, ImageDraw, ImageFont

    width, height = 1200, 900
    image = Image.new("RGB", (width, height), colour)
    draw = ImageDraw.Draw(image)
    # A darker band across the bottom reads as a table or soil line.
    draw.rectangle([0, height - 260, width, height], fill=shade(colour, -38))

    try:
        title_font = ImageFont.load_default(size=92)
        note_font = ImageFont.load_default(size=44)
    except TypeError:  # Pillow older than 10.1 ignores the size argument.
        title_font = note_font = ImageFont.load_default()

    def centred(text, font, y):
        left, top, right, bottom = draw.textbbox((0, 0), text, font=font)
        draw.text(
            ((width - (right - left)) / 2 - left, y - top),
            text,
            font=font,
            fill=(255, 255, 255),
        )

    centred(label, title_font, 330)
    centred(note, note_font, 470)

    buffer = BytesIO()
    image.save(buffer, format="JPEG", quality=86, optimize=True)
    return buffer.getvalue()


def _get_json(url):
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
        return json.load(response)


def _download(url):
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
        return response.read() or None


def _lead_image(article):
    """Return ``(file name, thumbnail url)`` for an article's lead image."""

    params = urllib.parse.urlencode(
        {
            "action": "query",
            "format": "json",
            "titles": article,
            "prop": "pageimages",
            "piprop": "thumbnail|name",
            "pithumbsize": str(THUMB_WIDTH),
            "redirects": "1",
        }
    )
    payload = _get_json(f"{WIKIPEDIA_API}?{params}")
    for page in (payload.get("query") or {}).get("pages", {}).values():
        thumbnail = (page.get("thumbnail") or {}).get("source")
        return page.get("pageimage"), thumbnail
    return None, None


def _licence_of(filename):
    """Return ``(licence, author)`` for a Commons file."""

    params = urllib.parse.urlencode(
        {
            "action": "query",
            "format": "json",
            "titles": f"File:{filename}",
            "prop": "imageinfo",
            "iiprop": "url|extmetadata",
        }
    )
    payload = _get_json(f"{COMMONS_API}?{params}")
    for page in ((payload.get("query") or {}).get("pages", {}) or {}).values():
        info = (page.get("imageinfo") or [{}])[0]
        meta = info.get("extmetadata") or {}
        licence = ((meta.get("LicenseShortName") or {}).get("value") or "").strip()
        author = _plain((meta.get("Artist") or {}).get("value") or "")
        return licence, author
    return "", ""


def _plain(value):
    """Strip the HTML Wikimedia embeds in its metadata fields."""

    text = []
    inside_tag = False
    for character in value:
        if character == "<":
            inside_tag = True
        elif character == ">":
            inside_tag = False
        elif not inside_tag:
            text.append(character)
    return " ".join("".join(text).split())[:120]


def subject_photo(article):
    """Fetch the lead photograph for ``article``.

    Returns ``(bytes, credit)``, or ``None`` when the article has no usable
    image or the network is unavailable.
    """

    if not article:
        return None
    try:
        filename, thumbnail = _lead_image(article)
    except (urllib.error.URLError, TimeoutError, OSError, ValueError):
        return None
    if not filename or not thumbnail:
        return None

    try:
        licence, author = _licence_of(filename)
    except (urllib.error.URLError, TimeoutError, OSError, ValueError):
        licence, author = "unknown", ""
    if licence.lower() in UNUSABLE_LICENCES:
        return None

    try:
        data = _download(thumbnail)
    except (urllib.error.URLError, TimeoutError, OSError):
        return None
    if not data:
        return None

    return data, {
        "article": article,
        "file": filename,
        "licence": licence or "unknown",
        "author": author,
        "page": (
            "https://commons.wikimedia.org/wiki/File:"
            + urllib.parse.quote(filename.replace(" ", "_"))
        ),
    }


def save_credits(entries):
    """Merge ``{title: credit}`` into the tracked credits file."""

    existing = {}
    if CREDITS_PATH.exists():
        try:
            existing = json.loads(CREDITS_PATH.read_text())
        except (OSError, ValueError):
            existing = {}
    existing.update(entries)
    CREDITS_PATH.parent.mkdir(parents=True, exist_ok=True)
    CREDITS_PATH.write_text(json.dumps(existing, indent=1, sort_keys=True) + "\n")
    return CREDITS_PATH

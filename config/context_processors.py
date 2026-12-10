"""Template values shared by every page."""

from pathlib import Path

from django.conf import settings


def _version(relative_path):
    """The file's modification time, used as a cache-busting query value.

    Static files carry no long-lived cache headers in development, so a browser
    may keep serving the copy it already holds after `npm run build` rewrites
    the stylesheet. Stamp the URL with the file's mtime and the browser sees a
    new URL, while an unchanged file keeps its cached copy.
    """

    path = Path(settings.BASE_DIR) / relative_path
    try:
        return path.stat().st_mtime_ns
    except OSError:
        return 0


def asset_versions(request):
    return {
        "css_version": _version("static/css_output/output.css"),
        "js_version": _version("static/js/flash.js"),
        "draft_js_version": _version("static/js/listing-draft.js"),
        "card_menu_js_version": _version("static/js/card-menu.js"),
        "category_js_version": _version("static/js/category-picker.js"),
        "date_js_version": _version("static/js/date-picker.js"),
        "scroll_js_version": _version("static/js/browse-scroll.js"),
        "search_js_version": _version("static/js/browse-search.js"),
        "gallery_js_version": _version("static/js/listing-gallery.js"),
        "menu_js_version": _version("static/js/menu-dialog.js"),
    }

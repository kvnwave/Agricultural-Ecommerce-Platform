"""Settings for the Unfold admin theme.

Kept out of ``settings.py`` so the admin's own configuration reads as one block.
Unfold draws the sidebar, the tables and the dashboard shell; the work that
fills the dashboard comes from ``staffpanel.dashboard``.
"""

from django.templatetags.static import static
from django.urls import reverse_lazy
from django.utils.translation import gettext_lazy as _

# Unfold wants colour channels as space-separated numbers. The ramp is built
# from --color-leaf-solid (#4E7A2F), so an admin button is the same green as a
# marketplace button.
_PRIMARY = {
    "50": "242 247 236",
    "100": "228 238 218",
    "200": "201 221 181",
    "300": "174 203 144",
    "400": "147 185 107",
    "500": "126 173 82",
    "600": "78 122 47",
    "700": "60 95 36",
    "800": "45 71 27",
    "900": "32 51 19",
    "950": "18 29 11",
}

_MODERATE = "staffpanel.navigation.can_moderate"
_MARKET_DATA = "staffpanel.navigation.can_manage_market_data"

UNFOLD = {
    "SITE_TITLE": _("Marketplace control panel"),
    "SITE_HEADER": _("Agricultural marketplace"),
    "SITE_SUBHEADER": _("Staff and administration"),
    "SITE_URL": "/listings/",
    "SHOW_HISTORY": True,
    "SHOW_VIEW_ON_SITE": True,
    "BORDER_RADIUS": "12px",
    # The marketplace has no dark theme, so the panel stays light on every
    # machine instead of following the operating system and landing dark text
    # on a dark card.
    "THEME": "light",
    "COLORS": {"primary": _PRIMARY},
    "ENVIRONMENT": "staffpanel.navigation.environment_callback",
    "DASHBOARD_CALLBACK": "staffpanel.dashboard.dashboard_callback",
    # The dashboard cards use classes that Unfold's own build cannot know about,
    # so one hand-written sheet styles them. See config/admin_panel docs.
    "STYLES": [lambda request: static("css/admin-panel.css")],
    "SIDEBAR": {
        "show_search": True,
        "show_all_applications": False,
        "navigation": [
            {
                "title": _("Overview"),
                "items": [
                    {
                        "title": _("Dashboard"),
                        "icon": "space_dashboard",
                        "link": reverse_lazy("admin:index"),
                    },
                ],
            },
            {
                "title": _("Moderation"),
                "separator": True,
                "items": [
                    {
                        "title": _("Complaints"),
                        "icon": "report",
                        "link": reverse_lazy("staff_reports"),
                        "badge": "staffpanel.navigation.open_report_badge",
                        "permission": _MODERATE,
                    },
                    {
                        "title": _("Price flags"),
                        "icon": "flag",
                        "link": reverse_lazy("staff_flags"),
                        "badge": "staffpanel.navigation.open_flag_badge",
                        "permission": _MODERATE,
                    },
                ],
            },
            {
                "title": _("Marketplace"),
                "separator": True,
                "items": [
                    {
                        "title": _("Listings"),
                        "icon": "storefront",
                        "link": reverse_lazy("admin:listings_listing_changelist"),
                    },
                    {
                        "title": _("Categories"),
                        "icon": "category",
                        "link": reverse_lazy("admin:listings_category_changelist"),
                    },
                    {
                        "title": _("Photos"),
                        "icon": "photo_library",
                        "link": reverse_lazy("admin:listings_listingimage_changelist"),
                    },
                    {
                        "title": _("Saved listings"),
                        "icon": "favorite",
                        "link": reverse_lazy("admin:listings_listinglike_changelist"),
                    },
                    {
                        "title": _("Deals"),
                        "icon": "receipt_long",
                        "link": reverse_lazy("admin:orders_order_changelist"),
                    },
                ],
            },
            {
                "title": _("Accounts"),
                "separator": True,
                "items": [
                    {
                        "title": _("Accounts"),
                        "icon": "group",
                        "link": reverse_lazy("admin:accounts_user_changelist"),
                    },
                    {
                        "title": _("Profiles"),
                        "icon": "badge",
                        "link": reverse_lazy("admin:accounts_profile_changelist"),
                    },
                    {
                        "title": _("Username changes"),
                        "icon": "manage_accounts",
                        "link": reverse_lazy(
                            "admin:accounts_usernamehistory_changelist"
                        ),
                    },
                ],
            },
            {
                "title": _("Market data"),
                "separator": True,
                "items": [
                    {
                        "title": _("Market prices"),
                        "icon": "monitoring",
                        "link": reverse_lazy("staff_prices"),
                        "permission": _MARKET_DATA,
                    },
                    {
                        "title": _("Per-admin report"),
                        "icon": "price_change",
                        "link": reverse_lazy("staff_admin_report"),
                        "permission": _MARKET_DATA,
                    },
                    {
                        "title": _("System report"),
                        "icon": "analytics",
                        "link": reverse_lazy("staff_analytics"),
                        "permission": _MARKET_DATA,
                    },
                ],
            },
            {
                "title": _("Records"),
                "separator": True,
                "items": [
                    {
                        "title": _("Staff actions"),
                        "icon": "history",
                        "link": reverse_lazy("staff_audit"),
                    },
                    {
                        "title": _("Audit entries"),
                        "icon": "shield_person",
                        "link": reverse_lazy("admin:auditlog_auditentry_changelist"),
                    },
                    {
                        "title": _("Translations"),
                        "icon": "translate",
                        "link": reverse_lazy(
                            "rosetta-file-list",
                            kwargs={"po_filter": "project"},
                        ),
                    },
                ],
            },
        ],
    },
}

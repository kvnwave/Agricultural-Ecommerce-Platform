"""
URL configuration for config project.

The `urlpatterns` list routes URLs to views. For more information please see:
    https://docs.djangoproject.com/en/6.1/topics/http/urls/
Examples:
Function views
    1. Add an import:  from my_app import views
    2. Add a URL to urlpatterns:  path('', views.home, name='home')
Class-based views
    1. Add an import:  from other_app.views import Home
    2. Add a URL to urlpatterns:  path('', Home.as_view(), name='home')
Including another URLconf
    1. Import the include() function: from django.urls import include, path
    2. Add a URL to urlpatterns:  path('blog/', include('blog.urls'))
"""
from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.urls import include, path
from django.views.generic import TemplateView

from accounts import views as accounts_views
from accounts.admin_forms import MarketplaceAdminAuthenticationForm
from config import language as language_views
from config.csp import csp_report_view
from config.health import health_check
from listings.views import listings_view
from notifications import views as notifications_views
from staffpanel import views as staffpanel_views

# Django admin uses its own login form; without this the marketplace
# lockout is skipped on /control-panel/login/ and failures are not counted.
admin.site.login_form = MarketplaceAdminAuthenticationForm

urlpatterns = [
    path("i18n/setlang/", language_views.set_language, name="set_language"),
    # The landing page is the marketplace feed itself: `/` and `/listings/`
    # render the same view, so opening the site root lands on the listings.
    path('', listings_view, name='home'),
    # Dependency-free liveness check; exempt from the app-wide request cap.
    path('healthz/', health_check, name='health_check'),
    # RA 10173 notice: signup links here, and the page names every field the
    # marketplace stores.
    path(
        'privacy/',
        TemplateView.as_view(template_name='privacy.html'),
        name='privacy_notice',
    ),
    # Before the admin include: the admin registers a catch-all under this
    # prefix and would swallow the catalog editor.
    # Before the admin include: the admin registers a catch-all under this
    # prefix and would swallow the staff pages. Every staff screen lives under
    # the control panel now; no marketplace page serves staff work.
    path(f"{settings.DJANGO_ADMIN_PATH}staff/", include("staffpanel.urls")),
    path(f"{settings.DJANGO_ADMIN_PATH}rosetta/", include("rosetta.urls")),
    path(settings.DJANGO_ADMIN_PATH, admin.site.urls),
    path('accounts/', accounts_views.profile_view, name='profile'),
    # Public seller shopfront. Usernames are the only handle exposed publicly.
    path(
        'farmers/<str:username>/',
        accounts_views.public_profile,
        name='farmer_profile',
    ),
    # A follow only reorders the visitor's own browse feed; it never notifies.
    path(
        'farmers/<str:username>/follow/',
        accounts_views.follow_toggle,
        name='follow_toggle',
    ),
    path(
        'accounts/become-farmer/',
        accounts_views.become_farmer,
        name='become_farmer',
    ),
    # Closing an account is a POST behind the Danger zone, and the owner
    # re-authenticates inside that form before anything changes.
    path(
        'accounts/deactivate/',
        accounts_views.profile_deactivate,
        name='profile_deactivate',
    ),
    # Deleting anonymizes the row, so the orders and reviews behind it survive.
    path(
        'accounts/delete/',
        accounts_views.profile_delete,
        name='profile_delete',
    ),
    # Settings dialogs: the Security rows post here instead of leaving the
    # profile page. The full allauth pages stay as the no-JS path.
    path(
        'accounts/security/email/',
        accounts_views.security_email,
        name='security_email',
    ),
    path(
        'accounts/security/password/',
        accounts_views.security_password,
        name='security_password',
    ),
    path(
        'accounts/security/google/',
        accounts_views.security_google,
        name='security_google',
    ),
    path(
        'accounts/security/email/change/',
        accounts_views.security_email_change,
        name='security_email_change',
    ),
    # The mailed link is the proof of the new inbox, so it works signed in or not.
    path(
        'accounts/email-change/<str:token>/',
        accounts_views.security_email_confirm,
        name='security_email_confirm',
    ),
    path(
        'accounts/security/card/',
        accounts_views.security_card,
        name='security_card',
    ),
    path(
        'accounts/username/',
        accounts_views.username_change,
        name='username_change',
    ),
    # Roles must be chosen before allauth starts a social OAuth handshake.
    path(
        'accounts/social/<str:provider>/start/<str:role>/',
        accounts_views.social_signup_start,
        name='social_signup_start',
    ),
    # allauth owns login, signup, verification, password reset, and social login.
    path('accounts/', include('allauth.urls')),
    path('chat/', include('chat.urls')),
    path('csp-report/', csp_report_view, name='csp_report'),
    path('categories/', include('listings.category_urls')),
    path('listings/', include('listings.urls')),
    path('notifications/', include('notifications.urls')),
    # Deals a farmer's accepted offers produced.
    path('orders/', include('orders.urls')),
    # Read-only reference prices: the listing form's fragment, and the
    # history page. Nothing under this prefix writes a price.
    path('prices/', include('pricing.urls')),
    path('reports/new/', staffpanel_views.report_create, name='report_create'),
    path('reviews/', include('reviews.urls')),
] + static(settings.STATIC_URL, document_root=settings.STATIC_ROOT) + static(
    settings.MEDIA_URL, document_root=settings.MEDIA_ROOT
)
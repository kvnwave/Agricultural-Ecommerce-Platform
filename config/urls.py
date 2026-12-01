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
from config.csp import csp_report_view
from config.health import health_check
from notifications import views as notifications_views

urlpatterns = [
    # Temporary main page: a bare menu of links, no header or navigation.
    path(
        '',
        TemplateView.as_view(template_name='home.html'),
        name='home',
    ),
    # Dependency-free liveness check; exempt from the app-wide request cap.
    path('healthz/', health_check, name='health_check'),
    path(settings.DJANGO_ADMIN_PATH, admin.site.urls),
    path('accounts/', accounts_views.profile_view, name='profile'),
    # Public seller shopfront. Usernames are the only handle exposed publicly.
    path(
        'farmers/<str:username>/',
        accounts_views.public_profile,
        name='farmer_profile',
    ),
    path(
        'accounts/become-farmer/',
        accounts_views.become_farmer,
        name='become_farmer',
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
] + static(settings.STATIC_URL, document_root=settings.STATIC_ROOT) + static(
    settings.MEDIA_URL, document_root=settings.MEDIA_ROOT
)
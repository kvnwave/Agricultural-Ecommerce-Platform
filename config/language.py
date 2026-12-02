"""The language switcher.

Django's own view sets the session and cookie. Wrapping it lets a signed-in
visitor's choice follow them to the next device and lets queued notification
email be rendered in the language they chose.
"""

from django.conf import settings
from django.views.decorators.http import require_POST
from django.views.i18n import set_language as django_set_language

from accounts.models import Profile


@require_POST
def set_language(request):
    response = django_set_language(request)
    language = request.POST.get("language")
    if request.user.is_authenticated and language in dict(settings.LANGUAGES):
        # Save through the model so ``updated_at`` moves with the choice; a
        # queryset update would leave the profile timestamp stale.
        profile = request.user.profile
        if profile.language != language:
            profile.language = language
            profile.save(update_fields=["language", "updated_at"])
    return response

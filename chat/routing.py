from django.urls import path

from . import consumers

websocket_urlpatterns = [
    path("ws/chat/<uuid:public_id>/", consumers.ChatConsumer.as_asgi()),
]

import collections
import json
import time

from channels.db import database_sync_to_async
from channels.generic.websocket import AsyncJsonWebsocketConsumer
from django.db import transaction
from django.db.models import Q

from .models import Conversation, Message
from .notify import notify_new_message

MAX_BODY_LENGTH = 2000
# Five messages per five seconds is enough for a conversation and limits the
# damage a single scripted connection can do.
RATE_LIMIT_COUNT = 5
RATE_LIMIT_WINDOW = 5.0


class ChatConsumer(AsyncJsonWebsocketConsumer):
    """Live messages for one conversation.

    The sender always comes from the authenticated scope user, never from the
    client payload, so a participant cannot post as the other party.
    """

    async def connect(self):
        public_id = self.scope["url_route"]["kwargs"]["public_id"]
        user = self.scope["user"]
        if not user.is_authenticated:
            # Closing before accept() rejects the handshake; the browser sees a
            # failed connection rather than a clean close code.
            await self.close(code=4401)
            return

        conversation = await self.get_conversation(public_id, user)
        if conversation is None:
            # Same response for "does not exist" and "not yours": a stranger
            # cannot probe which conversation ids are real.
            await self.close(code=4403)
            return

        self.user = user
        self.conversation_id = conversation.pk
        self.is_buyer = user.pk == conversation.buyer_id
        self.group = f"chat_{conversation.pk}"
        self.sent_at = collections.deque()

        await self.channel_layer.group_add(self.group, self.channel_name)
        await self.accept()

    async def disconnect(self, code):
        group = getattr(self, "group", None)
        if group:
            await self.channel_layer.group_discard(group, self.channel_name)

    async def receive_json(self, content, **kwargs):
        if not isinstance(content, dict):
            return

        body = content.get("body")
        if not isinstance(body, str):
            await self.send_json({"type": "error", "code": "invalid"})
            return
        body = body.strip()
        # TextField(max_length) is not enforced by the database, so the length
        # cap has to live here as well as in the HTML form.
        if not body or len(body) > MAX_BODY_LENGTH:
            await self.send_json({"type": "error", "code": "invalid"})
            return

        if self.rate_limited():
            await self.send_json({"type": "error", "code": "rate_limited"})
            return

        message = await self.save_message(body)
        await self.channel_layer.group_send(
            self.group,
            {
                "type": "chat.message",
                "payload": {
                    "type": "message",
                    "id": message.id,
                    "sender_id": message.sender_id,
                    "body": message.body,
                    "created_at": message.created_at.isoformat(),
                },
            },
        )

    def rate_limited(self):
        now = time.monotonic()
        while self.sent_at and now - self.sent_at[0] > RATE_LIMIT_WINDOW:
            self.sent_at.popleft()
        if len(self.sent_at) >= RATE_LIMIT_COUNT:
            return True
        self.sent_at.append(now)
        return False

    async def chat_message(self, event):
        await self.send_json(event["payload"])

    @classmethod
    async def decode_json(cls, text_data):
        """Treat a malformed frame as an empty payload instead of crashing.

        ``AsyncJsonWebsocketConsumer.decode_json`` lets ``json.JSONDecodeError``
        escape, which closes the socket on one bad client frame. Returning a
        dict without ``body`` reaches the normal "invalid" error path.
        """

        try:
            return json.loads(text_data)
        except ValueError:
            return {}

    @database_sync_to_async
    def get_conversation(self, public_id, user):
        return (
            Conversation.objects.filter(public_id=public_id)
            .filter(Q(buyer=user) | Q(farmer=user))
            .first()
        )

    @database_sync_to_async
    def save_message(self, body):
        """Persist before broadcasting; the group send happens after this returns."""

        with transaction.atomic():
            message = Message.objects.create(
                conversation_id=self.conversation_id,
                sender=self.user,
                body=body,
            )
            read_field = (
                "buyer_last_read_at" if self.is_buyer else "farmer_last_read_at"
            )
            Conversation.objects.filter(pk=self.conversation_id).update(
                last_message_at=message.created_at,
                **{read_field: message.created_at},
            )
            transaction.on_commit(lambda: notify_new_message(message.pk))
        return message

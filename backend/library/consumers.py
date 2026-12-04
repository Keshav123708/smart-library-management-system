"""WebSocket endpoint ``/ws/live/``.

The browser connects, then sends ``{"type": "auth", "token": "<JWT access>"}``
as its first message (tokens are kept out of URLs and server logs). The
socket is closed if no valid token arrives within ``AUTH_TIMEOUT`` seconds.
"""
import asyncio

from channels.db import database_sync_to_async
from channels.generic.websocket import AsyncJsonWebsocketConsumer
from django.contrib.auth import get_user_model
from rest_framework_simplejwt.exceptions import TokenError
from rest_framework_simplejwt.tokens import AccessToken

from .realtime import DASHBOARD_GROUP, SEATS_GROUP, user_group

AUTH_TIMEOUT = 10
CLOSE_AUTH_FAILED = 4401


@database_sync_to_async
def user_from_token(raw):
    try:
        token = AccessToken(raw)
    except TokenError:
        return None
    user_id = token.get('user_id')
    return get_user_model().objects.filter(pk=user_id, is_active=True).first()


class LiveConsumer(AsyncJsonWebsocketConsumer):
    async def connect(self):
        self.user = None
        self.groups_joined = []
        await self.accept()
        self.auth_timer = asyncio.create_task(self._auth_deadline())

    async def _auth_deadline(self):
        await asyncio.sleep(AUTH_TIMEOUT)
        if self.user is None:
            await self.close(code=CLOSE_AUTH_FAILED)

    async def disconnect(self, code):
        timer = getattr(self, 'auth_timer', None)
        if timer:
            timer.cancel()
        for group in getattr(self, 'groups_joined', []):
            await self.channel_layer.group_discard(group, self.channel_name)

    async def receive_json(self, content, **kwargs):
        kind = content.get('type') if isinstance(content, dict) else None
        if kind == 'auth':
            await self._authenticate(str(content.get('token', '')))
        elif kind == 'ping':
            await self.send_json({'type': 'pong'})
        elif self.user is None:
            await self.close(code=CLOSE_AUTH_FAILED)

    async def _authenticate(self, raw):
        user = await user_from_token(raw)
        if user is None:
            await self.send_json({'type': 'auth_failed'})
            await self.close(code=CLOSE_AUTH_FAILED)
            return
        self.user = user
        self.auth_timer.cancel()
        groups = [SEATS_GROUP, user_group(user.pk)]
        if user.is_library_admin:
            groups.append(DASHBOARD_GROUP)
        for group in groups:
            await self.channel_layer.group_add(group, self.channel_name)
        self.groups_joined = groups
        await self.send_json({'type': 'ready', 'groups': [g.split('.')[0] for g in groups]})

    async def forward(self, event):
        await self.send_json(event['payload'])

"""ASGI entry point: Django HTTP + WebSockets (Django Channels).

Run in production with:  daphne -b 0.0.0.0 -p 8000 slms.asgi:application
"""
import os

from django.core.asgi import get_asgi_application

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'slms.settings')
django_asgi_app = get_asgi_application()

# Imports that touch models must come after Django is set up.
from channels.routing import ProtocolTypeRouter, URLRouter  # noqa: E402
from channels.security.websocket import AllowedHostsOriginValidator  # noqa: E402
from django.urls import path  # noqa: E402

from library.consumers import LiveConsumer  # noqa: E402

application = ProtocolTypeRouter({
    'http': django_asgi_app,
    'websocket': AllowedHostsOriginValidator(URLRouter([
        path('ws/live/', LiveConsumer.as_asgi()),
    ])),
})

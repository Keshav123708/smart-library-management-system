"""Server → browser push over WebSockets (Django Channels).

Groups:
    seats        every signed-in client; one message per seat status change
    user.<id>    one user's devices; booking and notification changes
    dashboard    library administrators; gate scans and dashboard refresh hints

Every broadcast is deferred with ``transaction.on_commit`` so clients never
see a state that is later rolled back, and it never raises: a missing or
unreachable channel layer only means clients fall back to polling.
"""
import logging

from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer
from django.db import transaction
from django.utils import timezone

logger = logging.getLogger('slms.realtime')

SEATS_GROUP = 'seats'
DASHBOARD_GROUP = 'dashboard'


def user_group(user_id):
    return f'user.{user_id}'


def _send_now(group, payload):
    layer = get_channel_layer()
    if layer is None:
        return
    try:
        async_to_sync(layer.group_send)(group, {'type': 'forward', 'payload': payload})
    except Exception:  # noqa: BLE001 — real-time is best-effort; polling covers gaps
        logger.warning('Real-time send to %s failed', group, exc_info=True)


def send(group, payload):
    transaction.on_commit(lambda: _send_now(group, payload))


def seat_changed(seat_id):
    def _push():
        from . import services
        from .serializers import serialize_seat

        seat = services.seats_with_status().filter(pk=seat_id).first()
        if seat is None:
            return
        _send_now(SEATS_GROUP, {'type': 'seat', 'seat': serialize_seat(seat, timezone.now())})
        _send_now(DASHBOARD_GROUP, {'type': 'dashboard'})

    transaction.on_commit(_push)


def booking_changed(booking):
    send(user_group(booking.student.user_id),
         {'type': 'booking', 'booking_id': booking.pk, 'status': booking.status})


def notification_created(notification):
    send(user_group(notification.user_id), {
        'type': 'notification', 'id': notification.pk, 'title': notification.title,
        'body': notification.body, 'kind': notification.kind, 'url': notification.url,
    })


def scan_logged(log):
    send(DASHBOARD_GROUP, {
        'type': 'scan', 'event': log.event, 'result': log.result,
        'seat_id': log.booking.seat_id if log.booking_id else None,
    })

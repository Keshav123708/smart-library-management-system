"""Notifications: in-app + live WebSocket + email + Web Push.

``notify()`` writes a ``Notification`` row (the outbox), pushes it over the
WebSocket immediately after commit, and hands email / Web Push delivery to a
small background thread pool so requests never wait on SMTP or a push
service. The scheduler retries anything still pending or failed.
"""
import json
import logging
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

from django.conf import settings
from django.core.mail import send_mail
from django.db import close_old_connections, transaction
from django.utils import timezone

from . import realtime
from .models import Notification, PushSubscription
from .vapid import get_vapid_keys

logger = logging.getLogger('slms.notify')
_executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix='slms-notify')
MAX_ATTEMPTS = 3


def notify(user, title, body='', kind='info', url='/'):
    notification = Notification.objects.create(user=user, title=title, body=body, kind=kind, url=url)
    realtime.notification_created(notification)
    if settings.SLMS.get('DELIVER_IN_BACKGROUND', True):
        transaction.on_commit(lambda: _executor.submit(_deliver_in_thread, notification.pk))
    return notification


def _deliver_in_thread(notification_id):
    try:
        deliver(notification_id)
    except Exception:  # noqa: BLE001
        logger.exception('Delivery of notification %s failed', notification_id)
    finally:
        close_old_connections()


def _send_email(notification, user):
    address = user.contact_email
    if not user.notify_email or not address:
        return Notification.Delivery.SKIPPED
    link = settings.SLMS_PUBLIC_URL.rstrip('/') + (notification.url or '/')
    text = f'{notification.body}\n\nOpen SLMS: {link}\n\n— Nava Nalanda Central Library'
    try:
        send_mail(f'[SLMS] {notification.title}', text, settings.DEFAULT_FROM_EMAIL, [address])
        return Notification.Delivery.SENT
    except Exception:  # noqa: BLE001
        logger.warning('Email to %s failed', address, exc_info=True)
        return Notification.Delivery.FAILED


def _send_push(notification, user):
    subscriptions = list(user.push_subscriptions.all())
    keys = get_vapid_keys()
    if not user.notify_push or not subscriptions or not keys:
        return Notification.Delivery.SKIPPED
    from pywebpush import WebPushException, webpush

    payload = json.dumps({'title': notification.title, 'body': notification.body,
                          'url': notification.url or '/', 'tag': f'slms-{notification.kind}'})
    delivered = False
    for sub in subscriptions:
        try:
            webpush(
                subscription_info={'endpoint': sub.endpoint, 'keys': {'p256dh': sub.p256dh, 'auth': sub.auth}},
                data=payload, vapid_private_key=keys['private'],
                vapid_claims={'sub': settings.VAPID_SUBJECT}, ttl=600, timeout=10,
            )
            delivered = True
        except WebPushException as exc:
            status = getattr(exc.response, 'status_code', None)
            if status in (404, 410):  # browser unsubscribed — forget the endpoint
                sub.delete()
            else:
                logger.warning('Web push failed (%s)', status)
        except Exception:  # noqa: BLE001
            logger.warning('Web push failed', exc_info=True)
    return Notification.Delivery.SENT if delivered else Notification.Delivery.FAILED


def deliver(notification_id):
    pending = (Notification.Delivery.PENDING, Notification.Delivery.FAILED)
    with transaction.atomic():
        notification = (Notification.objects.select_for_update().select_related('user', 'user__student')
                        .filter(pk=notification_id).first())
        if notification is None or notification.delivery_attempts >= MAX_ATTEMPTS:
            return None
        if notification.email_status not in pending and notification.push_status not in pending:
            return notification
        notification.delivery_attempts += 1
        notification.save(update_fields=['delivery_attempts'])
    user = notification.user
    if notification.email_status in pending:
        notification.email_status = _send_email(notification, user)
    if notification.push_status in pending:
        notification.push_status = _send_push(notification, user)
    notification.save(update_fields=['email_status', 'push_status'])
    return notification


def retry_undelivered(now=None):
    """Scheduler job: retry recent notifications whose delivery is still open."""
    now = now or timezone.now()
    open_states = (Notification.Delivery.PENDING, Notification.Delivery.FAILED)
    ids = list(Notification.objects.filter(
        created_at__gte=now - timedelta(minutes=30), created_at__lte=now - timedelta(seconds=20),
        delivery_attempts__lt=MAX_ATTEMPTS,
    ).filter(email_status__in=open_states).values_list('pk', flat=True)[:100])
    ids += list(Notification.objects.filter(
        created_at__gte=now - timedelta(minutes=30), created_at__lte=now - timedelta(seconds=20),
        delivery_attempts__lt=MAX_ATTEMPTS, push_status__in=open_states,
    ).exclude(pk__in=ids).values_list('pk', flat=True)[:100])
    for pk in ids:
        deliver(pk)
    return len(ids)


def save_subscription(user, data, user_agent=''):
    keys = data.get('keys') or {}
    endpoint = data.get('endpoint', '')
    if not endpoint.startswith('https://') or not keys.get('p256dh') or not keys.get('auth'):
        raise ValueError('Invalid push subscription.')
    sub, _ = PushSubscription.objects.update_or_create(
        endpoint_hash=PushSubscription.hash_endpoint(endpoint),
        defaults={'endpoint': endpoint, 'user': user, 'p256dh': keys['p256dh'], 'auth': keys['auth'],
                  'user_agent': user_agent[:200]})
    return sub

"""Audit trail helper (exported from the admin reports)."""
from .models import AuditEvent


def client_ip(request):
    if request is None:
        return None
    forwarded = request.META.get('HTTP_X_FORWARDED_FOR', '')
    return (forwarded.split(',')[0].strip() if forwarded else request.META.get('REMOTE_ADDR')) or None


def record(action, actor=None, target='', details=None, request=None):
    if actor is None and request is not None and getattr(request, 'user', None) is not None:
        actor = request.user if request.user.is_authenticated else None
    return AuditEvent.objects.create(
        action=action, actor=actor, actor_label=actor.username if actor else 'system',
        target=str(target)[:60], details=details or {}, ip=client_ip(request),
    )

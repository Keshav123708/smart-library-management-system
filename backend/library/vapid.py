"""VAPID keys for Web Push (RFC 8292).

Production: set VAPID_PUBLIC_KEY / VAPID_PRIVATE_KEY (``manage.py generate_vapid_keys``).
Development (DEBUG): a key pair is generated once into ``var/vapid.json``.
"""
import json
import logging
from functools import lru_cache

from django.conf import settings

logger = logging.getLogger('slms.notify')


def generate_keys():
    from cryptography.hazmat.primitives import serialization
    from py_vapid import Vapid01, b64urlencode

    vapid = Vapid01()
    vapid.generate_keys()
    public = b64urlencode(vapid.public_key.public_bytes(
        serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint))
    private = b64urlencode(vapid.private_key.private_numbers().private_value.to_bytes(32, 'big'))
    return {'public': public, 'private': private}


@lru_cache(maxsize=1)
def get_vapid_keys():
    if settings.VAPID_PUBLIC_KEY and settings.VAPID_PRIVATE_KEY:
        return {'public': settings.VAPID_PUBLIC_KEY, 'private': settings.VAPID_PRIVATE_KEY}
    if not settings.DEBUG:
        return None
    path = settings.VAR_DIR / 'vapid.json'
    try:
        if path.exists():
            return json.loads(path.read_text())
        path.parent.mkdir(parents=True, exist_ok=True)
        keys = generate_keys()
        path.write_text(json.dumps(keys))
        logger.info('Generated development VAPID keys in %s', path)
        return keys
    except OSError:
        logger.warning('Could not create development VAPID keys', exc_info=True)
        return None

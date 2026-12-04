"""QR token encoding and image generation.

A QR code carries a compact, HMAC-signed string (``django.core.signing``)
holding the token id, booking id, purpose, nonce and expiry. The signature
ties the code cryptographically to one booking and one expiry timestamp, so a
QR cannot be forged or edited; the database record makes it single-use.
"""
import base64
import hmac
import io

import qrcode
from django.core import signing

SALT = 'slms.qr.v1'


class InvalidQR(Exception):
    pass


def encode_token(token):
    payload = {
        't': str(token.id),
        'b': token.booking_id,
        'p': token.purpose,
        'n': token.nonce,
        'e': int(token.expires_at.timestamp()) if token.expires_at else None,
    }
    return signing.dumps(payload, salt=SALT, compress=True)


def decode_token(value):
    """Return the verified payload dict, or raise ``InvalidQR``."""
    value = (value or '').strip()
    if not value or len(value) > 512:
        raise InvalidQR('Unrecognised QR code.')
    try:
        payload = signing.loads(value, salt=SALT)
    except signing.BadSignature as exc:
        raise InvalidQR('QR signature check failed. The code is not from SLMS or was altered.') from exc
    if not isinstance(payload, dict) or not {'t', 'b', 'p', 'n'} <= payload.keys():
        raise InvalidQR('Malformed QR payload.')
    return payload


def nonce_matches(payload, token):
    return hmac.compare_digest(str(payload.get('n', '')), token.nonce)


def qr_png_data_uri(text, box_size=8, border=2):
    qr = qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_M,
                       box_size=box_size, border=border)
    qr.add_data(text)
    qr.make(fit=True)
    image = qr.make_image(fill_color='black', back_color='white')
    buffer = io.BytesIO()
    image.save(buffer, format='PNG')
    return 'data:image/png;base64,' + base64.b64encode(buffer.getvalue()).decode('ascii')

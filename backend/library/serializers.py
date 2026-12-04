from typing import Optional

from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from . import qr, services
from .models import Amenity, Book, Booking, Notification, Waitlist, Zone


class ZoneSerializer(serializers.ModelSerializer):
    class Meta:
        model = Zone
        fields = ['code', 'name', 'description', 'floor']


class AmenitySerializer(serializers.ModelSerializer):
    class Meta:
        model = Amenity
        fields = ['code', 'label']


def serialize_seat(seat, now, viewer_roll_no=None, is_admin=False):
    status = services.status_of(seat, now)
    data = {
        'seat_id': seat.seat_id,
        'zone': seat.zone_id,
        'row': seat.row,
        'col': seat.col,
        'amenities': [a.code for a in seat.amenities.all()],
        'status': status,
        'bookable': services.is_bookable(status),
        'is_mine': bool(viewer_roll_no and seat.open_student_id == viewer_roll_no),
    }
    if status == 'pending' and seat.open_deadline:
        data['hold_expires_at'] = seat.open_deadline.isoformat()
    if is_admin:
        data['booking_id'] = seat.open_booking_id
        data['booked_by'] = seat.open_student_id
    return data


class QRSerializer(serializers.Serializer):
    purpose = serializers.ChoiceField(choices=['entry', 'exit'])
    token = serializers.CharField(help_text='Signed, single-use token encoded in the QR image.')
    image = serializers.CharField(help_text='PNG data URI of the QR code.')
    expires_at = serializers.DateTimeField(allow_null=True)


class BookingSerializer(serializers.ModelSerializer):
    seat_id = serializers.CharField(source='seat.seat_id', read_only=True)
    zone = serializers.CharField(source='seat.zone.name', read_only=True)
    amenities = serializers.SerializerMethodField()
    end_reason_display = serializers.CharField(source='get_end_reason_display', read_only=True)
    qr = serializers.SerializerMethodField()

    class Meta:
        model = Booking
        fields = ['id', 'seat_id', 'zone', 'amenities', 'status', 'created_at', 'entry_deadline',
                  'checked_in_at', 'ended_at', 'end_reason', 'end_reason_display', 'qr']
        read_only_fields = fields

    def get_amenities(self, booking) -> list[str]:
        return [a.label for a in booking.seat.amenities.all()]

    @extend_schema_field(QRSerializer(allow_null=True))
    def get_qr(self, booking):
        if not self.context.get('include_qr') or not booking.is_open:
            return None
        token = services.current_token(booking)
        if token is None:
            return None
        value = qr.encode_token(token)
        return {
            'purpose': token.purpose,
            'token': value,
            'image': qr.qr_png_data_uri(value),
            'expires_at': token.expires_at.isoformat() if token.expires_at else None,
        }


class BookSerializer(serializers.ModelSerializer):
    class Meta:
        model = Book
        fields = ['id', 'title', 'author', 'isbn', 'course_code', 'branch', 'semester',
                  'shelf_location', 'keywords', 'copies_total', 'copies_available']


class WaitlistSerializer(serializers.ModelSerializer):
    zone_name = serializers.SerializerMethodField()
    position = serializers.SerializerMethodField()
    offered_seat = serializers.CharField(source='offered_seat_id', read_only=True)
    offered_zone = serializers.CharField(source='offered_seat.zone_id', read_only=True, default=None)

    class Meta:
        model = Waitlist
        fields = ['id', 'zone', 'zone_name', 'status', 'joined_at', 'notified_at', 'offered_seat',
                  'offered_zone', 'position']
        read_only_fields = fields

    def get_zone_name(self, entry) -> str:
        return entry.zone.name if entry.zone else 'Any zone'

    def get_position(self, entry) -> Optional[int]:
        return services.waitlist_position(entry)


class JoinWaitlistSerializer(serializers.Serializer):
    zone = serializers.PrimaryKeyRelatedField(queryset=Zone.objects.all(), required=False,
                                              allow_null=True)


class CreateBookingSerializer(serializers.Serializer):
    seat_id = serializers.CharField(max_length=10)


class NotificationSerializer(serializers.ModelSerializer):
    class Meta:
        model = Notification
        fields = ['id', 'title', 'body', 'kind', 'url', 'created_at', 'read_at']


class ScanRequestSerializer(serializers.Serializer):
    token = serializers.CharField(max_length=512, trim_whitespace=True)
    device = serializers.CharField(max_length=60, required=False, allow_blank=True)


class SeatAdminUpdateSerializer(serializers.Serializer):
    is_active = serializers.BooleanField()

from django.db import connection
from django.db.models import Max
from django.shortcuts import get_object_or_404
from django.utils import timezone
from drf_spectacular.utils import OpenApiParameter, extend_schema, inline_serializer
from rest_framework import permissions, serializers, status
from rest_framework.response import Response
from rest_framework.views import APIView

from . import analytics, audit, forecast, notifications, realtime, reports, services
from .models import Amenity, Book, Booking, Notification, PushSubscription, Seat, Waitlist, Zone
from .vapid import get_vapid_keys
from .permissions import CanScan, IsLibraryAdmin, IsStudent
from .serializers import (AmenitySerializer, BookingSerializer, BookSerializer,
                          CreateBookingSerializer, JoinWaitlistSerializer, NotificationSerializer,
                          ScanRequestSerializer, SeatAdminUpdateSerializer, WaitlistSerializer,
                          ZoneSerializer, serialize_seat)


def error_response(exc):
    return Response({'detail': exc.message, 'code': exc.code}, status=exc.status)


def open_booking_for(student):
    return (Booking.objects.filter(student=student, status__in=Booking.OPEN_STATUSES)
            .select_related('seat__zone').prefetch_related('seat__amenities').first())


# --------------------------------------------------------------------------
# Seat map (O1) — polled by the client every few seconds (NFR: ≤ 5 s)
# --------------------------------------------------------------------------
class SeatMapView(APIView):
    @extend_schema(
        parameters=[
            OpenApiParameter('zone', str, description='Zone code filter'),
            OpenApiParameter('amenity', str, description='Comma-separated amenity codes (all must match)'),
        ],
        responses=inline_serializer('SeatMap', fields={
            'server_time': serializers.DateTimeField(),
            'zones': serializers.ListField(), 'amenities': serializers.ListField(),
            'seats': serializers.ListField(), 'counts': serializers.DictField(),
            'my_booking': serializers.DictField(allow_null=True),
        }),
    )
    def get(self, request):
        now = timezone.now()
        services.sweep(now, include_sessions=False)

        queryset = Seat.objects.all()
        zone = request.query_params.get('zone')
        if zone:
            queryset = queryset.filter(zone=zone)
        amenity_codes = [c for c in request.query_params.get('amenity', '').split(',') if c]
        for code in amenity_codes:
            queryset = queryset.filter(amenities=code)

        student = getattr(request.user, 'student', None)
        roll_no = student.roll_no if student else None
        is_admin = request.user.is_library_admin
        seats = [serialize_seat(seat, now, roll_no, is_admin)
                 for seat in services.seats_with_status(queryset.distinct())]

        counts = {'free': 0, 'pending': 0, 'active': 0, 'released': 0, 'unavailable': 0}
        for seat in seats:
            counts[seat['status']] += 1

        zones = []
        for z in Zone.objects.annotate(max_row=Max('seats__row'), max_col=Max('seats__col')):
            zones.append({**ZoneSerializer(z).data, 'rows': z.max_row or 0, 'cols': z.max_col or 0})

        my_booking = None
        if student:
            booking = open_booking_for(student)
            if booking:
                my_booking = BookingSerializer(booking).data

        return Response({
            'server_time': now.isoformat(),
            'library_open': services.library_is_open(now),
            'zones': zones,
            'amenities': AmenitySerializer(Amenity.objects.all(), many=True).data,
            'seats': seats,
            'counts': counts,
            'my_booking': my_booking,
        })


# --------------------------------------------------------------------------
# Bookings (O2, O3)
# --------------------------------------------------------------------------
class BookingListCreateView(APIView):
    permission_classes = [IsStudent]

    @extend_schema(responses=BookingSerializer(many=True))
    def get(self, request):
        bookings = (request.user.student.bookings.select_related('seat__zone')
                    .prefetch_related('seat__amenities')[:30])
        return Response(BookingSerializer(bookings, many=True).data)

    @extend_schema(request=CreateBookingSerializer, responses={201: BookingSerializer})
    def post(self, request):
        serializer = CreateBookingSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            booking = services.book_seat(request.user.student, serializer.validated_data['seat_id'])
        except services.BookingError as exc:
            return error_response(exc)
        audit.record('booking.created', target=booking.seat_id, details={'booking': booking.pk},
                     request=request)
        booking = Booking.objects.select_related('seat__zone').get(pk=booking.pk)
        return Response(BookingSerializer(booking, context={'include_qr': True}).data,
                        status=status.HTTP_201_CREATED)


class CurrentBookingView(APIView):
    permission_classes = [IsStudent]

    @extend_schema(responses=BookingSerializer)
    def get(self, request):
        services.sweep(include_sessions=False)
        booking = open_booking_for(request.user.student)
        if booking is None:
            last = request.user.student.bookings.select_related('seat__zone').first()
            return Response({'server_time': timezone.now().isoformat(), 'booking': None,
                             'last_booking': BookingSerializer(last).data if last else None})
        return Response({'server_time': timezone.now().isoformat(),
                         'booking': BookingSerializer(booking, context={'include_qr': True}).data})


class CancelBookingView(APIView):
    permission_classes = [IsStudent]

    @extend_schema(request=None, responses=BookingSerializer)
    def post(self, request, pk):
        booking = get_object_or_404(Booking, pk=pk, student=request.user.student)
        try:
            services.cancel_booking(booking)
        except services.BookingError as exc:
            return error_response(exc)
        audit.record('booking.cancelled', target=booking.seat_id, details={'booking': booking.pk},
                     request=request)
        booking.refresh_from_db()
        return Response(BookingSerializer(booking).data)


# --------------------------------------------------------------------------
# Semester books (O4)
# --------------------------------------------------------------------------
class MyBooksView(APIView):
    permission_classes = [IsStudent]

    @extend_schema(responses=inline_serializer('MyBooks', fields={
        'branch': serializers.CharField(), 'year': serializers.IntegerField(),
        'semester': serializers.IntegerField(), 'books': BookSerializer(many=True),
    }))
    def get(self, request):
        student = request.user.student
        semester = student.semester
        books = (Book.objects.filter(semester=semester, branch__in=[student.branch, ''])
                 .order_by('course_code', 'title'))
        return Response({
            'branch': student.branch, 'year': student.year, 'semester': semester,
            'books': BookSerializer(books, many=True).data,
        })


class BookListView(APIView):
    @extend_schema(parameters=[OpenApiParameter('branch', str), OpenApiParameter('semester', int),
                               OpenApiParameter('q', str)],
                   responses=BookSerializer(many=True))
    def get(self, request):
        books = Book.objects.all()
        params = request.query_params
        if params.get('branch'):
            books = books.filter(branch__in=[params['branch'], ''])
        if params.get('semester', '').isdigit():
            books = books.filter(semester=int(params['semester']))
        if params.get('q'):
            books = books.filter(title__icontains=params['q'])
        return Response(BookSerializer(books[:200], many=True).data)


# --------------------------------------------------------------------------
# Waitlist + notifications
# --------------------------------------------------------------------------
class WaitlistView(APIView):
    permission_classes = [IsStudent]

    @extend_schema(responses=WaitlistSerializer(many=True))
    def get(self, request):
        entries = request.user.student.waitlist_entries.filter(
            status__in=[Waitlist.Status.WAITING, Waitlist.Status.NOTIFIED]).select_related('zone')
        return Response(WaitlistSerializer(entries, many=True).data)

    @extend_schema(request=JoinWaitlistSerializer, responses={201: WaitlistSerializer})
    def post(self, request):
        serializer = JoinWaitlistSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            entry = services.join_waitlist(request.user.student, serializer.validated_data.get('zone'))
        except services.BookingError as exc:
            return error_response(exc)
        return Response(WaitlistSerializer(entry).data, status=status.HTTP_201_CREATED)


class WaitlistLeaveView(APIView):
    permission_classes = [IsStudent]

    @extend_schema(request=None, responses={204: None})
    def delete(self, request, pk):
        entry = get_object_or_404(Waitlist, pk=pk, student=request.user.student)
        entry.status = Waitlist.Status.CANCELLED
        entry.save(update_fields=['status'])
        return Response(status=status.HTTP_204_NO_CONTENT)


class NotificationListView(APIView):
    @extend_schema(responses=inline_serializer('Notifications', fields={
        'unread': serializers.IntegerField(), 'items': NotificationSerializer(many=True)}))
    def get(self, request):
        items = request.user.notifications.all()[:30]
        unread = request.user.notifications.filter(read_at__isnull=True).count()
        return Response({'unread': unread, 'items': NotificationSerializer(items, many=True).data})


class NotificationReadAllView(APIView):
    @extend_schema(request=None, responses={204: None})
    def post(self, request):
        Notification.objects.filter(user=request.user, read_at__isnull=True).update(read_at=timezone.now())
        return Response(status=status.HTTP_204_NO_CONTENT)


# --------------------------------------------------------------------------
# Gate scanner
# --------------------------------------------------------------------------
class GateScanView(APIView):
    permission_classes = [CanScan]
    throttle_scope = 'gate_scan'

    @extend_schema(request=ScanRequestSerializer, responses=inline_serializer('ScanResult', fields={
        'ok': serializers.BooleanField(), 'event': serializers.CharField(),
        'message': serializers.CharField(), 'seat_id': serializers.CharField(),
        'zone': serializers.CharField(), 'student_name': serializers.CharField(),
        'roll_no': serializers.CharField(), 'booking_id': serializers.IntegerField(allow_null=True),
        'scanned_at': serializers.DateTimeField(),
    }))
    def post(self, request):
        serializer = ScanRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        result = services.process_scan(serializer.validated_data['token'], staff=request.user,
                                       device=serializer.validated_data.get('device', ''))
        return Response(result.as_dict(), status=status.HTTP_200_OK)


# --------------------------------------------------------------------------
# Admin
# --------------------------------------------------------------------------
class AdminDashboardView(APIView):
    permission_classes = [IsLibraryAdmin]

    @extend_schema(responses=inline_serializer('Dashboard', fields={
        'summary': serializers.DictField(), 'today': serializers.DictField(),
        'zones': serializers.ListField(), 'heatmap': serializers.DictField(),
        'waitlist': serializers.ListField(), 'waitlist_trend': serializers.ListField(),
        'recent_scans': serializers.ListField(), 'active_sessions': serializers.ListField(),
        'anomalies': serializers.ListField(), 'scheduler': serializers.DictField(),
    }))
    def get(self, request):
        services.sweep(include_sessions=False)
        try:
            rng = analytics.parse_range(request.query_params)
        except ValueError as exc:
            return Response({'detail': str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        return Response(analytics.dashboard(rng))


class AdminSeatReleaseView(APIView):
    permission_classes = [IsLibraryAdmin]

    @extend_schema(request=None, responses={200: None})
    def post(self, request, seat_id):
        seat = get_object_or_404(Seat, pk=seat_id)
        booking = Booking.objects.filter(seat=seat, status__in=Booking.OPEN_STATUSES).first()
        if booking is None:
            return Response({'detail': f'Seat {seat_id} has no open booking.'},
                            status=status.HTTP_409_CONFLICT)
        services.release_booking(booking, Booking.EndReason.ADMIN)
        audit.record('seat.released_by_admin', target=seat_id,
                     details={'booking': booking.pk, 'student': booking.student_id}, request=request)
        return Response({'detail': f'Seat {seat_id} released.'})


class AdminSeatUpdateView(APIView):
    permission_classes = [IsLibraryAdmin]

    @extend_schema(request=SeatAdminUpdateSerializer, responses={200: None})
    def patch(self, request, seat_id):
        seat = get_object_or_404(Seat, pk=seat_id)
        serializer = SeatAdminUpdateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        seat.is_active = serializer.validated_data['is_active']
        seat.save(update_fields=['is_active'])
        audit.record('seat.enabled' if seat.is_active else 'seat.disabled', target=seat.pk, request=request)
        realtime.seat_changed(seat.pk)
        if not seat.is_active:
            booking = Booking.objects.filter(seat=seat, status__in=Booking.OPEN_STATUSES).first()
            if booking:
                services.release_booking(booking, Booking.EndReason.ADMIN)
        return Response({'seat_id': seat.pk, 'is_active': seat.is_active})


# --------------------------------------------------------------------------
# Occupancy forecast
# --------------------------------------------------------------------------
class ForecastView(APIView):
    """Predicted utilisation per zone and hour, with actuals for past hours."""

    @extend_schema(parameters=[OpenApiParameter('date', str, description='YYYY-MM-DD, default today')],
                   responses=inline_serializer('Forecast', fields={
                       'date': serializers.DateField(), 'model': serializers.DictField(allow_null=True),
                       'zones': serializers.ListField()}))
    def get(self, request):
        try:
            day = forecast.parse_day(request.query_params.get('date'))
            return Response(forecast.forecast_day(day))
        except ValueError as exc:
            return Response({'detail': str(exc)}, status=status.HTTP_400_BAD_REQUEST)


class ForecastTrainView(APIView):
    permission_classes = [IsLibraryAdmin]

    @extend_schema(request=None, responses={200: None})
    def post(self, request):
        try:
            record = forecast.train()
        except forecast.NotEnoughData as exc:
            return Response({'detail': str(exc)}, status=status.HTTP_409_CONFLICT)
        audit.record('forecast.trained', target=f'model {record.pk}',
                     details={'mae_pct': record.mae_pct}, request=request)
        return Response(forecast.model_summary(record))


# --------------------------------------------------------------------------
# Web Push
# --------------------------------------------------------------------------
class PushKeyView(APIView):
    @extend_schema(responses=inline_serializer('PushKey', fields={
        'public_key': serializers.CharField(allow_null=True)}))
    def get(self, request):
        keys = get_vapid_keys()
        return Response({'public_key': keys['public'] if keys else None})


class PushSubscribeView(APIView):
    @extend_schema(request=inline_serializer('PushSubscription', fields={
        'endpoint': serializers.URLField(), 'keys': serializers.DictField()}), responses={201: None})
    def post(self, request):
        try:
            notifications.save_subscription(request.user, request.data,
                                            request.META.get('HTTP_USER_AGENT', ''))
        except ValueError as exc:
            return Response({'detail': str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        return Response(status=status.HTTP_201_CREATED)

    @extend_schema(request=inline_serializer('PushUnsubscribe', fields={
        'endpoint': serializers.URLField()}), responses={204: None})
    def delete(self, request):
        endpoint = str(request.data.get('endpoint', ''))
        request.user.push_subscriptions.filter(endpoint_hash=PushSubscription.hash_endpoint(endpoint)).delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class PushTestView(APIView):
    @extend_schema(request=None, responses={202: None})
    def post(self, request):
        notifications.notify(request.user, 'Alerts are working',
                             'You will get seat and booking alerts on this device.', kind='success',
                             url='/account')
        return Response(status=status.HTTP_202_ACCEPTED)


# --------------------------------------------------------------------------
# Reports & exports
# --------------------------------------------------------------------------
class ReportView(APIView):
    permission_classes = [IsLibraryAdmin]
    throttle_scope = 'reports'
    builders = {
        'bookings.csv': reports.bookings_csv,
        'scans.csv': reports.scans_csv,
        'audit.csv': reports.audit_csv,
        'usage.pdf': None,
    }

    @extend_schema(parameters=[OpenApiParameter('from', str), OpenApiParameter('to', str)],
                   responses={(200, 'application/octet-stream'): bytes})
    def get(self, request, name):
        if name not in self.builders:
            return Response({'detail': 'Unknown report.'}, status=status.HTTP_404_NOT_FOUND)
        try:
            rng = analytics.parse_range(request.query_params)
        except ValueError as exc:
            return Response({'detail': str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        audit.record('report.exported', target=name, details=rng.as_dict(), request=request)
        if name == 'usage.pdf':
            return reports.usage_pdf(rng, generated_by=request.user.username)
        return self.builders[name](rng)


class HealthView(APIView):
    """Liveness probe for the load balancer / container orchestrator."""

    permission_classes = [permissions.AllowAny]
    authentication_classes = []

    @extend_schema(responses=inline_serializer('Health', fields={
        'status': serializers.CharField(), 'database': serializers.BooleanField(),
        'scheduler_healthy': serializers.BooleanField()}))
    def get(self, request):
        try:
            connection.ensure_connection()
            db_ok = True
        except Exception:  # noqa: BLE001
            db_ok = False
        scheduler = analytics.scheduler_health() if db_ok else {'healthy': False}
        return Response({'status': 'ok' if db_ok else 'degraded', 'database': db_ok,
                         'scheduler_healthy': scheduler['healthy']},
                        status=status.HTTP_200_OK if db_ok else status.HTTP_503_SERVICE_UNAVAILABLE)

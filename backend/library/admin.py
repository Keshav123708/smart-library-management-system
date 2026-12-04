from django.contrib import admin, messages

from . import services
from .models import (Amenity, AuditEvent, Book, Booking, ExamPeriod, ForecastModel, Notification,
                     PushSubscription, QRToken, ScanLog, SchedulerHeartbeat, Seat, Waitlist, Zone)


@admin.register(Zone)
class ZoneAdmin(admin.ModelAdmin):
    list_display = ['code', 'name', 'floor', 'display_order']


@admin.register(Amenity)
class AmenityAdmin(admin.ModelAdmin):
    list_display = ['code', 'label']


@admin.register(Seat)
class SeatAdmin(admin.ModelAdmin):
    list_display = ['seat_id', 'zone', 'row', 'col', 'is_active']
    list_filter = ['zone', 'is_active', 'amenities']
    search_fields = ['seat_id']
    filter_horizontal = ['amenities']
    list_editable = ['is_active']


@admin.register(Book)
class BookAdmin(admin.ModelAdmin):
    list_display = ['title', 'author', 'course_code', 'branch', 'semester', 'copies_available',
                    'copies_total']
    list_filter = ['branch', 'semester']
    search_fields = ['title', 'author', 'isbn', 'course_code']


class QRTokenInline(admin.TabularInline):
    model = QRToken
    extra = 0
    can_delete = False
    readonly_fields = ['purpose', 'issued_at', 'expires_at', 'used_at', 'revoked_at']
    fields = readonly_fields


@admin.action(description='Release selected open bookings')
def release_selected(modeladmin, request, queryset):
    released = sum(services.release_booking(b, Booking.EndReason.ADMIN)
                   for b in queryset.filter(status__in=Booking.OPEN_STATUSES))
    messages.success(request, f'Released {released} booking(s).')


@admin.register(Booking)
class BookingAdmin(admin.ModelAdmin):
    list_display = ['id', 'seat', 'student', 'status', 'created_at', 'checked_in_at', 'ended_at',
                    'end_reason']
    list_filter = ['status', 'end_reason', 'seat__zone']
    search_fields = ['student__roll_no', 'student__name', 'seat__seat_id']
    date_hierarchy = 'created_at'
    raw_id_fields = ['student', 'seat']
    readonly_fields = ['created_at', 'entry_deadline', 'checked_in_at', 'ended_at', 'end_reason',
                       'status']
    inlines = [QRTokenInline]
    actions = [release_selected]


@admin.register(ScanLog)
class ScanLogAdmin(admin.ModelAdmin):
    list_display = ['scanned_at', 'event', 'result', 'student', 'booking', 'reason', 'scanned_by']
    list_filter = ['event', 'result']
    search_fields = ['student__roll_no', 'reason']
    date_hierarchy = 'scanned_at'
    raw_id_fields = ['booking', 'student']

    def has_change_permission(self, request, obj=None):
        return False  # audit trail is append-only


@admin.register(Waitlist)
class WaitlistAdmin(admin.ModelAdmin):
    list_display = ['student', 'zone', 'status', 'joined_at', 'notified_at', 'offered_seat']
    list_filter = ['status', 'zone']
    raw_id_fields = ['student', 'offered_seat']


@admin.register(Notification)
class NotificationAdmin(admin.ModelAdmin):
    list_display = ['user', 'title', 'kind', 'created_at', 'read_at', 'email_status', 'push_status']
    list_filter = ['kind', 'email_status', 'push_status']


@admin.register(PushSubscription)
class PushSubscriptionAdmin(admin.ModelAdmin):
    list_display = ['user', 'user_agent', 'created_at']
    raw_id_fields = ['user']


@admin.register(ExamPeriod)
class ExamPeriodAdmin(admin.ModelAdmin):
    list_display = ['name', 'start_date', 'end_date']


@admin.register(ForecastModel)
class ForecastModelAdmin(admin.ModelAdmin):
    list_display = ['trained_at', 'algorithm', 'training_days', 'mae_pct', 'baseline_mae_pct',
                    'interval_coverage', 'is_active']
    readonly_fields = [f.name for f in ForecastModel._meta.fields]


@admin.register(AuditEvent)
class AuditEventAdmin(admin.ModelAdmin):
    list_display = ['at', 'actor_label', 'action', 'target', 'ip']
    list_filter = ['action']
    search_fields = ['actor_label', 'target']
    date_hierarchy = 'at'
    readonly_fields = ['at', 'actor', 'actor_label', 'action', 'target', 'details', 'ip']

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False  # append-only


@admin.register(SchedulerHeartbeat)
class SchedulerHeartbeatAdmin(admin.ModelAdmin):
    list_display = ['job', 'last_run_at', 'last_released', 'last_error']

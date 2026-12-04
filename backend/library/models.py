"""SLMS data model — mirrors the ER diagram in Section 4.2 (Figure 4).

Seat status is *derived* from the seat's open booking rather than stored as
an independent flag, so the seat map cannot drift out of sync with bookings.
"""
import hashlib
import secrets
import uuid

from django.conf import settings
from django.db import models
from django.utils import timezone

from accounts.models import Student


def new_nonce():
    return secrets.token_urlsafe(16)


class Zone(models.Model):
    code = models.CharField(max_length=4, primary_key=True)
    name = models.CharField(max_length=60)
    description = models.CharField(max_length=200, blank=True)
    floor = models.CharField(max_length=30, blank=True)
    display_order = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ['display_order', 'code']

    def __str__(self):
        return f'{self.code} — {self.name}'


class Amenity(models.Model):
    code = models.SlugField(max_length=30, primary_key=True)
    label = models.CharField(max_length=60)

    class Meta:
        ordering = ['label']
        verbose_name_plural = 'amenities'

    def __str__(self):
        return self.label


class Seat(models.Model):
    seat_id = models.CharField(max_length=10, primary_key=True)
    zone = models.ForeignKey(Zone, on_delete=models.PROTECT, related_name='seats')
    row = models.PositiveSmallIntegerField(help_text='Grid row within the zone (1-based).')
    col = models.PositiveSmallIntegerField(help_text='Grid column within the zone (1-based).')
    amenities = models.ManyToManyField(Amenity, blank=True, related_name='seats')
    is_active = models.BooleanField(default=True, help_text='Untick to take a seat out of service.')

    class Meta:
        ordering = ['zone__display_order', 'row', 'col']
        constraints = [
            models.UniqueConstraint(fields=['zone', 'row', 'col'], name='unique_seat_position'),
        ]

    def __str__(self):
        return self.seat_id


class Book(models.Model):
    """Semester textbook suggested to students of a branch + semester (O4)."""

    title = models.CharField(max_length=200)
    author = models.CharField(max_length=200, blank=True)
    isbn = models.CharField(max_length=20, blank=True)
    course_code = models.CharField(max_length=20, blank=True)
    branch = models.CharField(max_length=100, blank=True,
                              help_text='Leave blank for books common to every branch.')
    semester = models.PositiveSmallIntegerField()
    shelf_location = models.CharField(max_length=40, blank=True)
    keywords = models.CharField(max_length=300, blank=True,
                                help_text='Topics covered, comma-separated. Used by the smart book search.')
    copies_total = models.PositiveSmallIntegerField(default=1)
    copies_available = models.PositiveSmallIntegerField(default=1)

    class Meta:
        ordering = ['semester', 'course_code', 'title']
        indexes = [models.Index(fields=['branch', 'semester'])]

    def __str__(self):
        return f'{self.title} (Sem {self.semester})'


class Booking(models.Model):
    class Status(models.TextChoices):
        PENDING = 'pending', 'Pending — awaiting gate scan'
        ACTIVE = 'active', 'Active — checked in'
        RELEASED = 'released', 'Released'

    class EndReason(models.TextChoices):
        QR_EXPIRED = 'qr_expired', 'QR not scanned within the window'
        EXITED = 'exited', 'Exit scanned at gate'
        CANCELLED = 'cancelled', 'Cancelled by student'
        SESSION_TIMEOUT = 'session_timeout', 'Session limit / library closing'
        ADMIN = 'admin', 'Released by administrator'

    OPEN_STATUSES = (Status.PENDING, Status.ACTIVE)

    student = models.ForeignKey(Student, on_delete=models.CASCADE, related_name='bookings')
    seat = models.ForeignKey(Seat, on_delete=models.CASCADE, related_name='bookings')
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PENDING,
                              db_index=True)
    created_at = models.DateTimeField(default=timezone.now, db_index=True)
    entry_deadline = models.DateTimeField(help_text='Entry QR must be scanned before this time.')
    checked_in_at = models.DateTimeField(null=True, blank=True)
    ended_at = models.DateTimeField(null=True, blank=True)
    end_reason = models.CharField(max_length=20, choices=EndReason.choices, blank=True)
    reminder_sent_at = models.DateTimeField(null=True, blank=True, editable=False)
    ending_warned_at = models.DateTimeField(null=True, blank=True, editable=False)

    # Portable "one open booking per seat / per student" guarantee. These hold
    # the seat id / roll number while the booking is open and NULL afterwards;
    # UNIQUE allows many NULLs on MySQL, PostgreSQL and SQLite alike (MySQL has
    # no partial unique indexes, so a conditional UniqueConstraint would be ignored).
    open_seat_lock = models.CharField(max_length=10, null=True, blank=True, unique=True,
                                      editable=False)
    open_student_lock = models.CharField(max_length=9, null=True, blank=True, unique=True,
                                         editable=False)

    class Meta:
        ordering = ['-created_at']

    @property
    def is_open(self):
        return self.status in self.OPEN_STATUSES

    def __str__(self):
        return f'#{self.pk} {self.seat_id} → {self.student_id} [{self.status}]'


class QRToken(models.Model):
    """Single-use token encoded in the booking QR (SRS 2.2.4.3).

    The QR payload is an HMAC-signed blob containing the token id, booking id,
    purpose, nonce and expiry; see ``library.qr``.
    """

    class Purpose(models.TextChoices):
        ENTRY = 'entry', 'Entry'
        EXIT = 'exit', 'Exit'

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    booking = models.ForeignKey(Booking, on_delete=models.CASCADE, related_name='qr_tokens')
    purpose = models.CharField(max_length=5, choices=Purpose.choices)
    nonce = models.CharField(max_length=32, default=new_nonce, editable=False)
    issued_at = models.DateTimeField(default=timezone.now)
    expires_at = models.DateTimeField(null=True, blank=True,
                                      help_text='Empty for exit tokens (valid while session is active).')
    used_at = models.DateTimeField(null=True, blank=True)
    revoked_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['-issued_at']

    @property
    def is_usable(self):
        if self.used_at or self.revoked_at:
            return False
        return self.expires_at is None or timezone.now() <= self.expires_at

    def __str__(self):
        return f'{self.purpose} token for booking #{self.booking_id}'


class ScanLog(models.Model):
    """SCAN_LOG entity — every gate scan, accepted or rejected."""

    class Event(models.TextChoices):
        ENTRY = 'entry', 'Entry'
        EXIT = 'exit', 'Exit'
        UNKNOWN = 'unknown', 'Unknown'

    class Result(models.TextChoices):
        ACCEPTED = 'accepted', 'Accepted'
        REJECTED = 'rejected', 'Rejected'

    booking = models.ForeignKey(Booking, on_delete=models.SET_NULL, null=True, blank=True,
                                related_name='scan_logs')
    student = models.ForeignKey(Student, on_delete=models.SET_NULL, null=True, blank=True,
                                related_name='scan_logs')
    event = models.CharField(max_length=7, choices=Event.choices)
    result = models.CharField(max_length=8, choices=Result.choices)
    reason = models.CharField(max_length=120, blank=True)
    scanned_at = models.DateTimeField(default=timezone.now, db_index=True)
    scanned_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
                                   null=True, blank=True, related_name='+')
    device = models.CharField(max_length=60, blank=True)

    class Meta:
        ordering = ['-scanned_at']

    def __str__(self):
        return f'{self.event} {self.result} @ {self.scanned_at:%d %b %H:%M:%S}'


class Waitlist(models.Model):
    class Status(models.TextChoices):
        WAITING = 'waiting', 'Waiting'
        NOTIFIED = 'notified', 'Notified — seat became free'
        FULFILLED = 'fulfilled', 'Booked a seat'
        CANCELLED = 'cancelled', 'Cancelled'

    student = models.ForeignKey(Student, on_delete=models.CASCADE, related_name='waitlist_entries')
    zone = models.ForeignKey(Zone, on_delete=models.CASCADE, null=True, blank=True,
                             help_text='Empty = any zone.')
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.WAITING,
                              db_index=True)
    joined_at = models.DateTimeField(default=timezone.now)
    notified_at = models.DateTimeField(null=True, blank=True)
    offered_seat = models.ForeignKey(Seat, on_delete=models.SET_NULL, null=True, blank=True,
                                     related_name='+')

    class Meta:
        ordering = ['joined_at']

    def __str__(self):
        return f'{self.student_id} waiting for {self.zone_id or "any zone"} [{self.status}]'


class Notification(models.Model):
    """In-app notification; also the outbox for email and web push delivery."""

    class Delivery(models.TextChoices):
        PENDING = 'pending', 'Pending'
        SENT = 'sent', 'Sent'
        SKIPPED = 'skipped', 'Skipped (opted out / no address)'
        FAILED = 'failed', 'Failed'

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
                             related_name='notifications')
    title = models.CharField(max_length=120)
    body = models.CharField(max_length=300, blank=True)
    kind = models.CharField(max_length=20, default='info')
    url = models.CharField(max_length=200, blank=True, help_text='App path opened from the alert.')
    created_at = models.DateTimeField(default=timezone.now)
    read_at = models.DateTimeField(null=True, blank=True)
    email_status = models.CharField(max_length=8, choices=Delivery.choices, default=Delivery.PENDING)
    push_status = models.CharField(max_length=8, choices=Delivery.choices, default=Delivery.PENDING)
    delivery_attempts = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return self.title


class PushSubscription(models.Model):
    """A browser's Web Push endpoint (one per device/browser)."""

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
                             related_name='push_subscriptions')
    endpoint = models.URLField(max_length=1000)
    # MySQL/MariaDB cannot index long URLs as UNIQUE, so uniqueness is on a hash.
    endpoint_hash = models.CharField(max_length=64, unique=True, editable=False)
    p256dh = models.CharField(max_length=200)
    auth = models.CharField(max_length=100)
    user_agent = models.CharField(max_length=200, blank=True)
    created_at = models.DateTimeField(default=timezone.now)

    @staticmethod
    def hash_endpoint(endpoint):
        return hashlib.sha256(endpoint.encode()).hexdigest()

    def save(self, *args, **kwargs):
        self.endpoint_hash = self.hash_endpoint(self.endpoint)
        super().save(*args, **kwargs)

    def __str__(self):
        return f'Push endpoint for {self.user}'


class ExamPeriod(models.Model):
    """Exam weeks drive library demand; used as a forecast feature."""

    name = models.CharField(max_length=60)
    start_date = models.DateField()
    end_date = models.DateField()

    class Meta:
        ordering = ['-start_date']

    def __str__(self):
        return f'{self.name} ({self.start_date} – {self.end_date})'


class ForecastModel(models.Model):
    """Metadata and evaluation of one trained occupancy-forecast model."""

    trained_at = models.DateTimeField(default=timezone.now)
    algorithm = models.CharField(max_length=80)
    file_path = models.CharField(max_length=300, blank=True)
    training_days = models.PositiveIntegerField(default=0)
    samples = models.PositiveIntegerField(default=0)
    holdout_days = models.PositiveSmallIntegerField(default=7)
    mae_pct = models.FloatField(null=True, help_text='Mean absolute error, % of zone capacity.')
    baseline_mae_pct = models.FloatField(null=True, help_text='Seasonal-average baseline MAE.')
    within_10_pct = models.FloatField(null=True, help_text='Share of holdout hours within ±10 points.')
    interval_coverage = models.FloatField(null=True, help_text='Share of actuals inside the 80% band.')
    feature_importance = models.JSONField(default=dict, blank=True)
    is_active = models.BooleanField(default=True)
    notes = models.CharField(max_length=200, blank=True)

    class Meta:
        ordering = ['-trained_at']
        get_latest_by = 'trained_at'

    def __str__(self):
        return f'{self.algorithm} @ {self.trained_at:%d %b %H:%M}'


class AuditEvent(models.Model):
    """Append-only record of security-relevant and administrative actions."""

    at = models.DateTimeField(default=timezone.now, db_index=True)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True,
                              blank=True, related_name='+')
    actor_label = models.CharField(max_length=60, blank=True)
    action = models.CharField(max_length=40, db_index=True)
    target = models.CharField(max_length=60, blank=True)
    details = models.JSONField(default=dict, blank=True)
    ip = models.GenericIPAddressField(null=True, blank=True)

    class Meta:
        ordering = ['-at']

    def __str__(self):
        return f'{self.at:%d %b %H:%M} {self.actor_label} {self.action} {self.target}'


class SchedulerHeartbeat(models.Model):
    """Written by the scheduler on every sweep so its health can be monitored."""

    job = models.CharField(max_length=40, primary_key=True)
    last_run_at = models.DateTimeField()
    last_released = models.PositiveIntegerField(default=0)
    last_error = models.CharField(max_length=300, blank=True)

    def __str__(self):
        return f'{self.job} @ {self.last_run_at}'

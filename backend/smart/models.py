from django.conf import settings
from django.db import models
from django.utils import timezone


class ChatMessage(models.Model):
    """One turn of a user's conversation with the library assistant."""

    class Role(models.TextChoices):
        USER = 'user', 'User'
        ASSISTANT = 'assistant', 'Assistant'

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
                             related_name='chat_messages')
    role = models.CharField(max_length=10, choices=Role.choices)
    content = models.TextField()
    created_at = models.DateTimeField(default=timezone.now, db_index=True)
    # actions offered (book / cancel / waitlist), tools used, model, ai|offline
    meta = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ['created_at', 'id']

    def __str__(self):
        return f'{self.user} [{self.role}] {self.content[:40]}'


class IssueReport(models.Model):
    """Problem reported by a student (broken seat, noise, AC …), triaged by AI."""

    class Category(models.TextChoices):
        SEAT = 'seat', 'Seat / furniture'
        POWER = 'power', 'Power / charging'
        NOISE = 'noise', 'Noise / disturbance'
        CLEAN = 'cleanliness', 'Cleanliness'
        CLIMATE = 'climate', 'Temperature / AC'
        NETWORK = 'network', 'Wi-Fi / computers'
        LIGHTING = 'lighting', 'Lighting'
        SAFETY = 'safety', 'Safety / security'
        BOOKS = 'books', 'Books / catalogue'
        OTHER = 'other', 'Other'

    class Priority(models.TextChoices):
        LOW = 'low', 'Low'
        MEDIUM = 'medium', 'Medium'
        HIGH = 'high', 'High'

    class Status(models.TextChoices):
        OPEN = 'open', 'Open'
        IN_PROGRESS = 'in_progress', 'In progress'
        RESOLVED = 'resolved', 'Resolved'

    reporter = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True,
                                 related_name='issue_reports')
    seat = models.ForeignKey('library.Seat', on_delete=models.SET_NULL, null=True, blank=True,
                             related_name='issues')
    text = models.CharField(max_length=1000)
    category = models.CharField(max_length=12, choices=Category.choices, default=Category.OTHER)
    priority = models.CharField(max_length=6, choices=Priority.choices, default=Priority.MEDIUM)
    summary = models.CharField(max_length=120, blank=True)
    suggested_action = models.CharField(max_length=200, blank=True)
    triaged_by = models.CharField(max_length=80, blank=True, help_text='"rules" or the AI model used.')
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.OPEN, db_index=True)
    created_at = models.DateTimeField(default=timezone.now, db_index=True)
    resolved_at = models.DateTimeField(null=True, blank=True)
    resolved_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True,
                                    blank=True, related_name='+')
    resolution_note = models.CharField(max_length=300, blank=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f'#{self.pk} {self.category}/{self.priority}: {self.summary or self.text[:40]}'

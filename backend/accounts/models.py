from django.contrib.auth.models import AbstractUser
from django.db import models

from .roll_number import parse_roll_number, validate_roll_number, year_and_semester


class User(AbstractUser):
    """Login account. Students log in with their roll number as username."""

    class Role(models.TextChoices):
        STUDENT = 'student', 'Student'
        GATE_STAFF = 'gate', 'Gate staff'
        ADMIN = 'admin', 'Library administrator'

    role = models.CharField(max_length=10, choices=Role.choices, default=Role.STUDENT)
    must_change_password = models.BooleanField(
        default=False, help_text='Force a password change at next login (set on bulk import).')
    notify_email = models.BooleanField(default=True, help_text='Send alerts by email.')
    notify_push = models.BooleanField(default=True, help_text='Send alerts as browser push notifications.')

    @property
    def contact_email(self):
        student = getattr(self, 'student', None)
        return (student.email if student and student.email else '') or self.email

    @property
    def is_library_admin(self):
        return self.is_superuser or self.role == self.Role.ADMIN

    @property
    def can_scan(self):
        return self.is_library_admin or self.role == self.Role.GATE_STAFF


class BranchCode(models.Model):
    """Programme code (digits 5–6 of the roll number) → branch name."""

    code = models.CharField(max_length=2, primary_key=True)
    branch = models.CharField(max_length=100)
    short_name = models.CharField(max_length=20, blank=True)
    programme_years = models.PositiveSmallIntegerField(default=4)
    notes = models.CharField(max_length=200, blank=True)

    class Meta:
        ordering = ['code']

    def __str__(self):
        return f'{self.code} — {self.branch}'


class Student(models.Model):
    """STUDENT entity of the ER diagram (Figure 4), keyed by roll number."""

    UNASSIGNED = 'Unassigned'

    roll_no = models.CharField(max_length=9, primary_key=True, validators=[validate_roll_number])
    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name='student')
    name = models.CharField(max_length=100)
    email = models.EmailField(blank=True)
    admission_year = models.PositiveSmallIntegerField(editable=False)
    programme_code = models.CharField(max_length=2, editable=False)
    branch = models.CharField(
        max_length=100, blank=True,
        help_text='Detected from the roll number. Edit to override an incorrect detection.')
    year_override = models.PositiveSmallIntegerField(
        null=True, blank=True, help_text='Leave empty to derive from the roll number.')
    semester_override = models.PositiveSmallIntegerField(
        null=True, blank=True, help_text='Leave empty to derive from the roll number.')
    is_blocked = models.BooleanField(default=False, help_text='Blocked students cannot book seats.')

    class Meta:
        ordering = ['roll_no']

    def save(self, *args, **kwargs):
        parsed = parse_roll_number(self.roll_no)
        self.admission_year = parsed.admission_year
        self.programme_code = parsed.programme_code
        if not self.branch:
            self.branch = self.detect_branch(parsed.programme_code)
        super().save(*args, **kwargs)

    @staticmethod
    def detect_branch(programme_code):
        mapping = BranchCode.objects.filter(code=programme_code).first()
        return mapping.branch if mapping else Student.UNASSIGNED

    def _programme_years(self):
        mapping = BranchCode.objects.filter(code=self.programme_code).only('programme_years').first()
        return mapping.programme_years if mapping else 4

    @property
    def year(self):
        if self.year_override:
            return self.year_override
        return year_and_semester(self.admission_year, programme_years=self._programme_years())[0]

    @property
    def semester(self):
        if self.semester_override:
            return self.semester_override
        return year_and_semester(self.admission_year, programme_years=self._programme_years())[1]

    def __str__(self):
        return f'{self.roll_no} — {self.name}'

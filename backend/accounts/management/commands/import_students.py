"""Bulk-create student accounts from a CSV exported by the academic office.

CSV columns (header row required): roll_no, name, email (optional), password (optional)

    python manage.py import_students students.csv --default-password "Change@Me1"

Students imported with the default password must change it at first login.
Branch, year and semester are detected from the roll number automatically.
"""
import csv

from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from accounts.models import Student, User
from accounts.roll_number import validate_roll_number


class Command(BaseCommand):
    help = 'Import student accounts from CSV (roll_no,name,email,password).'

    def add_arguments(self, parser):
        parser.add_argument('csv_path')
        parser.add_argument('--default-password', default=None,
                            help='Used when a row has no password; forces a change at first login.')
        parser.add_argument('--update', action='store_true', help='Update names/emails of existing students.')

    def handle(self, csv_path, default_password=None, update=False, **opts):
        created = updated = skipped = 0
        errors = []
        try:
            handle = open(csv_path, newline='', encoding='utf-8-sig')
        except OSError as exc:
            raise CommandError(f'Cannot open {csv_path}: {exc}') from exc
        with handle, transaction.atomic():
            reader = csv.DictReader(handle)
            if not reader.fieldnames or not {'roll_no', 'name'} <= set(reader.fieldnames):
                raise CommandError('CSV must have at least the columns: roll_no, name')
            for line, row in enumerate(reader, start=2):
                roll = (row.get('roll_no') or '').strip()
                name = (row.get('name') or '').strip()
                email = (row.get('email') or '').strip()
                password = (row.get('password') or '').strip() or default_password
                try:
                    validate_roll_number(roll)
                except ValidationError as exc:
                    errors.append(f'line {line}: {roll!r} — {exc.messages[0]}')
                    continue
                student = Student.objects.filter(roll_no=roll).first()
                if student:
                    if update:
                        student.name, student.email = name or student.name, email or student.email
                        student.save()
                        updated += 1
                    else:
                        skipped += 1
                    continue
                if not password:
                    errors.append(f'line {line}: {roll} — no password and no --default-password given')
                    continue
                user = User.objects.create_user(
                    username=roll, password=password, email=email, role=User.Role.STUDENT,
                    must_change_password=not row.get('password'))
                Student.objects.create(roll_no=roll, user=user, name=name or roll, email=email)
                created += 1
        for err in errors:
            self.stderr.write(err)
        self.stdout.write(self.style.SUCCESS(
            f'Created {created}, updated {updated}, skipped {skipped}, errors {len(errors)}.'))

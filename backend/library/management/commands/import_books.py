"""Import the semester book list from CSV.

Columns (header row required):
    title, author, isbn, course_code, branch, semester, shelf_location, copies, keywords (optional)

Leave ``branch`` empty for books common to every branch (e.g. first year).
``branch`` must match the branch names in the Branch codes table exactly.

    python manage.py import_books semester_books.csv [--replace]
"""
import csv

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from library.models import Book


class Command(BaseCommand):
    help = 'Import semester textbooks from CSV.'

    def add_arguments(self, parser):
        parser.add_argument('csv_path')
        parser.add_argument('--replace', action='store_true', help='Delete all existing books first.')

    def handle(self, csv_path, replace=False, **opts):
        try:
            handle = open(csv_path, newline='', encoding='utf-8-sig')
        except OSError as exc:
            raise CommandError(f'Cannot open {csv_path}: {exc}') from exc
        count, errors = 0, []
        with handle, transaction.atomic():
            reader = csv.DictReader(handle)
            if not reader.fieldnames or not {'title', 'semester'} <= set(reader.fieldnames):
                raise CommandError('CSV must have at least the columns: title, semester')
            if replace:
                Book.objects.all().delete()
            for line, row in enumerate(reader, start=2):
                try:
                    semester = int(row['semester'])
                    copies = int(row.get('copies') or 1)
                except ValueError:
                    errors.append(f'line {line}: semester/copies must be numbers')
                    continue
                Book.objects.update_or_create(
                    title=row['title'].strip(), branch=(row.get('branch') or '').strip(),
                    semester=semester,
                    defaults={
                        'author': (row.get('author') or '').strip(),
                        'isbn': (row.get('isbn') or '').strip(),
                        'course_code': (row.get('course_code') or '').strip(),
                        'shelf_location': (row.get('shelf_location') or '').strip(),
                        'keywords': (row.get('keywords') or '').strip()[:300],
                        'copies_total': copies, 'copies_available': copies,
                    })
                count += 1
        for err in errors:
            self.stderr.write(err)
        self.stdout.write(self.style.SUCCESS(f'Imported {count} books ({len(errors)} errors).'))

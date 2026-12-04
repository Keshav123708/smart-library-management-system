"""Seed demo data: zones, 208 seats, branch codes, semester books, users.

    python manage.py seed_demo                 # layout, books, demo accounts
    python manage.py seed_demo --history 56    # + 8 weeks of synthetic usage, then trains the forecast
    python manage.py seed_demo --live          # + occupy some seats right now

Branch codes and the book list are *demo data*. Replace them with the
institute's official programme codes and the library's semester book lists
(``import_books`` / Django admin) before going live.
"""
import random
from datetime import timedelta

from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from accounts.models import BranchCode, Student, User
from library import qr, services
from library import forecast
from library.models import Amenity, Book, Booking, ExamPeriod, ScanLog, Seat, Waitlist, Zone

CSE = 'Computer Science and Engineering'

ZONES = [
    # code, name, description, floor, rows, cols
    ('A', 'Silent Reading Hall', 'Strictly silent individual study.', 'Ground floor', 8, 8),
    ('B', 'Reference Section', 'Quiet study next to the reference stacks.', 'First floor', 6, 8),
    ('C', 'Digital Zone', 'Every desk has a power outlet; some have terminals.', 'First floor', 6, 8),
    ('D', 'Group Study Area', 'Shared tables where low-voice discussion is allowed.', 'Second floor', 6, 8),
]

AMENITIES = [
    ('power', 'Power outlet'), ('window', 'Near window'), ('silent', 'Silent zone'),
    ('lamp', 'Desk lamp'), ('computer', 'Computer terminal'), ('group', 'Group table'),
    ('accessible', 'Wheelchair accessible'),
]

# Programme codes observed in the project team's own roll numbers (all B.E. CSE).
BRANCH_CODES = [
    ('03', CSE, 'CSE', 'Seen in roll nos. 102303520, 102303710, 102303022 — verify with registry'),
    ('13', CSE, 'CSE', 'Seen in roll no. 102313031 — verify with registry'),
    ('15', CSE, 'CSE', 'Seen in roll no. 102315315 — verify with registry'),
]

# Topics per course code — feeds the smart (TF-IDF) book search.
BOOK_KEYWORDS = {
    'Maths-I': 'calculus, differential equations, matrices, linear algebra, series, integration',
    'Programming': 'c language, pointers, arrays, functions, loops, structures, file handling',
    'Physics': 'optics, quantum mechanics, lasers, electromagnetism, semiconductors, waves',
    'Electrical': 'circuits, ac dc, transformers, motors, kirchhoff, network theorems',
    'Drawing': 'projections, orthographic, isometric, sections, cad, engineering graphics',
    'Maths-II': 'fourier series, laplace transform, complex analysis, vector calculus, pde',
    'DSA': 'data structures, linked list, stack, queue, trees, graphs, sorting, searching, hashing',
    'Discrete Maths': 'logic, sets, relations, combinatorics, graph theory, proofs, recurrence',
    'Digital Electronics': 'logic gates, boolean algebra, flip flops, counters, combinational circuits',
    'OOP': 'classes, objects, inheritance, polymorphism, templates, c++',
    'Algorithms': 'algorithm design, complexity, dynamic programming, greedy, graphs, np completeness',
    'OS': 'operating systems, processes, threads, scheduling, memory management, deadlock, file systems',
    'DBMS': 'databases, sql, normalization, er model, transactions, indexing, relational algebra',
    'COA': 'computer architecture, cpu, pipelining, memory hierarchy, cache, instruction set',
    'Networks': 'computer networks, tcp ip, routing, http, protocols, osi model, sockets',
    'TOC': 'automata, regular languages, context free grammar, turing machines, computability',
    'SE': 'software engineering, sdlc, agile, requirements, testing, uml, project management',
    'AI': 'artificial intelligence, search, agents, knowledge representation, planning, probability',
    'Compilers': 'compiler design, lexical analysis, parsing, syntax tree, code generation, optimization',
    'ML': 'machine learning, regression, classification, decision trees, neural networks, learning theory',
    'Security': 'cryptography, encryption, rsa, aes, network security, hashing, authentication',
    'Graphics': 'computer graphics, rendering, opengl, transformations, shading, rasterization',
    'Deep Learning': 'deep learning, neural networks, cnn, rnn, backpropagation, optimization',
    'Distributed Systems': 'distributed systems, consistency, replication, consensus, fault tolerance',
    'Cloud': 'cloud computing, virtualization, aws, saas, paas, iaas, containers',
}
# Books whose topics differ from their course code's
TITLE_KEYWORDS = {
    'Designing Data-Intensive Applications': ('distributed databases, data systems, replication, partitioning, '
                                              'stream processing, scalability, storage engines'),
    'Clean Architecture': 'software design, clean code, solid principles, architecture, design patterns',
}

# (title, author, course_code, branch, semester). branch '' = common to all branches.
BOOKS = [
    ('Higher Engineering Mathematics', 'B. S. Grewal', 'Maths-I', '', 1),
    ('Programming in ANSI C', 'E. Balagurusamy', 'Programming', '', 1),
    ('Engineering Physics', 'H. K. Malik, A. K. Singh', 'Physics', '', 1),
    ('Basic Electrical Engineering', 'D. P. Kothari, I. J. Nagrath', 'Electrical', '', 2),
    ('Engineering Drawing', 'N. D. Bhatt', 'Drawing', '', 2),
    ('Advanced Engineering Mathematics', 'Erwin Kreyszig', 'Maths-II', '', 2),
    ('Fundamentals of Data Structures in C', 'Horowitz, Sahni, Anderson-Freed', 'DSA', CSE, 3),
    ('Discrete Mathematics and Its Applications', 'Kenneth H. Rosen', 'Discrete Maths', CSE, 3),
    ('Digital Design', 'M. Morris Mano, Michael D. Ciletti', 'Digital Electronics', CSE, 3),
    ('Object-Oriented Programming with C++', 'E. Balagurusamy', 'OOP', CSE, 3),
    ('Introduction to Algorithms', 'Cormen, Leiserson, Rivest, Stein', 'Algorithms', CSE, 4),
    ('Operating System Concepts', 'Silberschatz, Galvin, Gagne', 'OS', CSE, 4),
    ('Database System Concepts', 'Silberschatz, Korth, Sudarshan', 'DBMS', CSE, 4),
    ('Computer System Architecture', 'M. Morris Mano', 'COA', CSE, 4),
    ('Computer Networking: A Top-Down Approach', 'James Kurose, Keith Ross', 'Networks', CSE, 5),
    ('Introduction to the Theory of Computation', 'Michael Sipser', 'TOC', CSE, 5),
    ('Software Engineering: A Practitioner\'s Approach', 'Roger S. Pressman', 'SE', CSE, 5),
    ('Artificial Intelligence: A Modern Approach', 'Stuart Russell, Peter Norvig', 'AI', CSE, 5),
    ('Compilers: Principles, Techniques, and Tools', 'Aho, Lam, Sethi, Ullman', 'Compilers', CSE, 6),
    ('Machine Learning', 'Tom M. Mitchell', 'ML', CSE, 6),
    ('Cryptography and Network Security', 'William Stallings', 'Security', CSE, 6),
    ('Computer Graphics with OpenGL', 'Hearn, Baker, Carithers', 'Graphics', CSE, 6),
    ('Deep Learning', 'Goodfellow, Bengio, Courville', 'Deep Learning', CSE, 7),
    ('Distributed Systems', 'Maarten van Steen, Andrew S. Tanenbaum', 'Distributed Systems', CSE, 7),
    ('Cloud Computing: Concepts, Technology & Architecture', 'Thomas Erl et al.', 'Cloud', CSE, 7),
    ('Designing Data-Intensive Applications', 'Martin Kleppmann', 'Elective', CSE, 8),
    ('Clean Architecture', 'Robert C. Martin', 'Elective', CSE, 8),
]

TEAM = [
    ('102303520', 'Keshav Sharma'), ('102303710', 'Shashank Batra'), ('102313031', 'Ryan Mittal'),
    ('102315315', 'Yash Goyal'), ('102303022', 'Ritwik Sharma'),
]

STUDENT_PASSWORD = 'Student@2026'
ADMIN_PASSWORD = 'Admin@2026'
GATE_PASSWORD = 'Gate@2026'

# Relative entry demand per hour (8:00–22:00), used for synthetic history.
HOURLY_DEMAND = {8: 2, 9: 5, 10: 8, 11: 9, 12: 6, 13: 4, 14: 7, 15: 8, 16: 9, 17: 7,
                 18: 5, 19: 7, 20: 8, 21: 6, 22: 2}
WEEKDAY_FACTOR = [1.0, 1.0, 0.95, 1.0, 0.85, 0.55, 0.45]


# Which zone students pick at each time of day: silent hall in the morning,
# group study in the evening, the digital zone steady all day.
def zone_weights(hour):
    if hour < 12:
        return {'A': 0.42, 'B': 0.24, 'C': 0.22, 'D': 0.12}
    if hour < 17:
        return {'A': 0.30, 'B': 0.25, 'C': 0.25, 'D': 0.20}
    return {'A': 0.22, 'B': 0.13, 'C': 0.25, 'D': 0.40}


class Command(BaseCommand):
    help = 'Seed SLMS demo data (zones, 208 seats, books, demo accounts, optional usage history).'

    def add_arguments(self, parser):
        parser.add_argument('--history', type=int, default=0, metavar='DAYS',
                            help='Generate synthetic usage for the last DAYS days.')
        parser.add_argument('--live', action='store_true',
                            help='Occupy a share of seats right now so the map looks busy.')
        parser.add_argument('--demo-students', type=int, default=150,
                            help='Number of synthetic demo students to create.')
        parser.add_argument('--seed', type=int, default=316)

    @transaction.atomic
    def handle(self, *args, **opts):
        rng = random.Random(opts['seed'])
        self._layout()
        self._books()
        students = self._accounts(opts['demo_students'])
        msg = [f'{Seat.objects.count()} seats in {Zone.objects.count()} zones',
               f'{Book.objects.count()} books', f'{Student.objects.count()} students']
        if opts['history']:
            self._exam_periods(opts['history'])
            n = self._history(rng, students, opts['history'])
            msg.append(f'{n} historical bookings')
        if opts['live']:
            n = self._live(rng, students)
            msg.append(f'{n} live bookings')
        self.stdout.write(self.style.SUCCESS('Seeded: ' + ', '.join(msg)))
        if opts['history']:
            transaction.on_commit(self._train)
        self.stdout.write(
            f'\nDemo logins\n  admin      / {ADMIN_PASSWORD}   (library administrator)\n'
            f'  gate       / {GATE_PASSWORD}    (gate scanner)\n'
            f'  102303520  / {STUDENT_PASSWORD} (student — any team roll number works)\n')

    # ------------------------------------------------------------------
    def _layout(self):
        amenities = {code: Amenity.objects.update_or_create(code=code, defaults={'label': label})[0]
                     for code, label in AMENITIES}
        for order, (code, name, desc, floor, rows, cols) in enumerate(ZONES):
            zone, _ = Zone.objects.update_or_create(code=code, defaults={
                'name': name, 'description': desc, 'floor': floor, 'display_order': order})
            number = 0
            for row in range(1, rows + 1):
                for col in range(1, cols + 1):
                    number += 1
                    seat, _ = Seat.objects.get_or_create(
                        seat_id=f'{code}{number:02d}', defaults={'zone': zone, 'row': row, 'col': col})
                    tags = []
                    if col in (1, cols):
                        tags.append('window')
                    if row == 1 and col <= 2:
                        tags.append('accessible')
                    if code == 'A':
                        tags.append('silent')
                        if col % 2 == 0:
                            tags.append('power')
                        if row % 2 == 1:
                            tags.append('lamp')
                    elif code == 'B':
                        if col in (4, 5):
                            tags.append('power')
                        tags.append('lamp')
                    elif code == 'C':
                        tags.append('power')
                        if row <= 2:
                            tags.append('computer')
                    elif code == 'D':
                        tags.append('group')
                        if row % 2 == 0:
                            tags.append('power')
                    seat.amenities.set([amenities[t] for t in tags])

    def _books(self):
        for title, author, course, branch, semester in BOOKS:
            copies = 6 if branch == '' else 4
            Book.objects.update_or_create(title=title, branch=branch, semester=semester, defaults={
                'author': author, 'course_code': course, 'copies_total': copies,
                'copies_available': copies, 'shelf_location': f'S{semester}-{course[:3].upper()}',
                'keywords': TITLE_KEYWORDS.get(title, BOOK_KEYWORDS.get(course, ''))})

    def _accounts(self, demo_count):
        for code, branch, short, notes in BRANCH_CODES:
            BranchCode.objects.update_or_create(code=code, defaults={
                'branch': branch, 'short_name': short, 'notes': notes})

        admin, created = User.objects.get_or_create(username='admin', defaults={
            'role': User.Role.ADMIN, 'is_staff': True, 'is_superuser': True,
            'first_name': 'Library', 'last_name': 'Admin'})
        if created:
            admin.set_password(ADMIN_PASSWORD)
            admin.save()
        gate, created = User.objects.get_or_create(username='gate', defaults={
            'role': User.Role.GATE_STAFF, 'first_name': 'Gate', 'last_name': 'Desk'})
        if created:
            gate.set_password(GATE_PASSWORD)
            gate.save()

        people = list(TEAM)
        prefixes = ['1023', '1024', '1025', '1022']
        codes = ['03', '13', '15']
        for i in range(demo_count):
            roll = f'{prefixes[i % 4]}{codes[i % 3]}{100 + i:03d}'
            people.append((roll, f'Demo Student {i + 1:03d}'))

        students = []
        for roll, name in people:
            student = Student.objects.filter(roll_no=roll).first()
            if student is None:
                user = User.objects.create_user(username=roll, password=STUDENT_PASSWORD,
                                                role=User.Role.STUDENT)
                student = Student.objects.create(roll_no=roll, user=user, name=name)
            students.append(student)
        return students

    def _train(self):
        try:
            record = forecast.train()
            self.stdout.write(self.style.SUCCESS(
                f'Forecast model trained: MAE {record.mae_pct} pts vs baseline {record.baseline_mae_pct} pts.'))
        except forecast.NotEnoughData as exc:
            self.stdout.write(f'Forecast not trained: {exc}')

    def _exam_periods(self, days):
        today = timezone.localdate()
        if days >= 35:
            ExamPeriod.objects.get_or_create(name='Mid-semester exams (demo)', defaults={
                'start_date': today - timedelta(days=33), 'end_date': today - timedelta(days=27)})
        ExamPeriod.objects.get_or_create(name='End-semester exams (demo)', defaults={
            'start_date': today - timedelta(days=6), 'end_date': today + timedelta(days=10)})

    def _history(self, rng, students, days):
        now = timezone.now()
        seats_by_zone = {}
        for seat in Seat.objects.all():
            seats_by_zone.setdefault(seat.zone_id, []).append(seat)
        exams = forecast.exam_days(timezone.localdate() - timedelta(days=days), timezone.localdate())
        bookings, logs, waits = [], [], []
        today = timezone.localtime(now).replace(hour=0, minute=0, second=0, microsecond=0)
        for offset in range(days, -1, -1):  # offset 0 = earlier today
            day = today - timedelta(days=offset)
            exam_boost = 1.45 if day.date() in exams else 1.0
            factor = WEEKDAY_FACTOR[day.weekday()] * exam_boost
            for hour, demand in HOURLY_DEMAND.items():
                weights = zone_weights(hour)
                for _ in range(int(demand * factor * rng.uniform(0.75, 1.25) * 4.5)):
                    start = day + timedelta(hours=hour, minutes=rng.randint(0, 59))
                    if start + timedelta(minutes=30) > now:
                        continue  # the current hour is covered by --live
                    student = rng.choice(students)
                    zone = rng.choices(list(weights), weights=list(weights.values()))[0]
                    seat = rng.choice(seats_by_zone[zone])
                    no_show = rng.random() < 0.12
                    entry = start + timedelta(minutes=rng.randint(1, 9))
                    if no_show:
                        bookings.append(Booking(
                            student=student, seat=seat, status=Booking.Status.RELEASED,
                            created_at=start, entry_deadline=start + timedelta(minutes=10),
                            ended_at=start + timedelta(minutes=10),
                            end_reason=Booking.EndReason.QR_EXPIRED))
                        continue
                    end = entry + timedelta(minutes=rng.randint(35, 210))
                    if end >= now:  # today's visits must already be over
                        end = max(entry + timedelta(minutes=5), now - timedelta(minutes=rng.randint(1, 20)))
                    bookings.append(Booking(
                        student=student, seat=seat, status=Booking.Status.RELEASED, created_at=start,
                        entry_deadline=start + timedelta(minutes=10), checked_in_at=entry,
                        ended_at=end, end_reason=Booking.EndReason.EXITED))
                if demand >= 8 and rng.random() < 0.6 * factor:
                    for _ in range(rng.randint(1, 4)):
                        waits.append(Waitlist(
                            student=rng.choice(students), zone=rng.choice(seats_by_zone[zone]).zone,
                            status=Waitlist.Status.FULFILLED,
                            joined_at=day + timedelta(hours=hour, minutes=rng.randint(0, 59))))
        created = Booking.objects.bulk_create(bookings, batch_size=1000)
        for booking in created:
            if booking.checked_in_at:
                logs.append(ScanLog(booking=booking, student=booking.student, event='entry',
                                    result='accepted', reason='Entry confirmed (seeded)',
                                    scanned_at=booking.checked_in_at))
                logs.append(ScanLog(booking=booking, student=booking.student, event='exit',
                                    result='accepted', reason='Exit logged (seeded)',
                                    scanned_at=booking.ended_at))
        ScanLog.objects.bulk_create(logs, batch_size=1000)
        Waitlist.objects.bulk_create(waits, batch_size=1000)
        return len(created)

    def _live(self, rng, students):
        team_rolls = {roll for roll, _ in TEAM}
        candidates = [s for s in students if s.roll_no not in team_rolls]
        rng.shuffle(candidates)
        seats = [s for s in services.seats_with_status() if services.status_of(s) == 'free']
        rng.shuffle(seats)
        count = 0
        for student, seat in zip(candidates, seats[: int(len(seats) * 0.55)]):
            if Booking.objects.filter(student=student, status__in=Booking.OPEN_STATUSES).exists():
                continue
            booking = services.book_seat(student, seat.seat_id)
            count += 1
            if rng.random() < 0.85:  # most have already walked in
                token = booking.qr_tokens.get(purpose='entry')
                services.process_scan(qr.encode_token(token), device='seed')
        return count

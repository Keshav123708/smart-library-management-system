"""Roll-number parsing (report Sections 1.1, 1.10 and Objective O4).

TIET roll numbers are read as ``10 YY PP NNN``:

* ``10``  – institute prefix
* ``YY``  – two-digit admission year (``23`` → 2023)
* ``PP``  – programme / branch code, looked up in the ``BranchCode`` table
* ``NNN`` – serial number within the programme

Example: ``102303520`` → admitted 2023, programme code ``03``.

The programme-code → branch mapping lives in the database (``BranchCode``)
so the library administration can correct or extend it from the admin panel
without a code change — this is the "admin override" mitigation listed in the
risk matrix (Table 4).
"""
import re
from dataclasses import dataclass
from datetime import date

from django.core.exceptions import ValidationError

ROLL_NUMBER_RE = re.compile(r'^10(?P<yy>\d{2})(?P<pp>\d{2})(?P<serial>\d{3})$')

# Odd semester starts in July, even semester in January.
ACADEMIC_YEAR_START_MONTH = 7
PROGRAMME_YEARS = 4


@dataclass(frozen=True)
class ParsedRollNumber:
    roll_no: str
    admission_year: int
    programme_code: str
    serial: str


def validate_roll_number(value):
    if not ROLL_NUMBER_RE.match(str(value or '').strip()):
        raise ValidationError(
            'Roll number must be 9 digits in the format 10YYPPNNN (e.g. 102303520).',
            code='invalid_roll_number',
        )


def parse_roll_number(value):
    value = str(value or '').strip()
    match = ROLL_NUMBER_RE.match(value)
    if not match:
        validate_roll_number(value)  # raises with a helpful message
    return ParsedRollNumber(
        roll_no=value,
        admission_year=2000 + int(match.group('yy')),
        programme_code=match.group('pp'),
        serial=match.group('serial'),
    )


def year_and_semester(admission_year, today=None, programme_years=PROGRAMME_YEARS):
    """Return (year_of_study, semester) for a student admitted in ``admission_year``.

    Students join in July. Jul–Dec is the odd semester, Jan–Jun the even one.
    e.g. admitted 2023 → Feb 2026 is Year 3 / Semester 6.
    """
    today = today or date.today()
    in_odd_semester = today.month >= ACADEMIC_YEAR_START_MONTH
    year = today.year - admission_year + (1 if in_odd_semester else 0)
    year = max(1, min(programme_years, year))
    semester = 2 * year - 1 if in_odd_semester else 2 * year
    return year, semester

"""CSV exports and the PDF usage report for library administrators."""
import csv
import io
from datetime import date, datetime

from django.http import HttpResponse, StreamingHttpResponse
from django.utils import timezone

from . import analytics
from .models import AuditEvent, Booking, ScanLog

FORMULA_PREFIXES = ('=', '+', '-', '@', '\t', '\r')


def _cell(value):
    """Neutralise spreadsheet formula injection (CSV injection)."""
    if value is None:
        return ''
    if isinstance(value, datetime):
        return timezone.localtime(value).strftime('%Y-%m-%d %H:%M:%S')
    if isinstance(value, date):
        return value.isoformat()
    text = str(value)
    return "'" + text if text.startswith(FORMULA_PREFIXES) else text


class _Echo:
    def write(self, value):
        return value


def _stream_csv(filename, header, rows):
    writer = csv.writer(_Echo())

    def generate():
        yield '﻿'  # BOM so Excel opens UTF-8 correctly
        yield writer.writerow(header)
        for row in rows:
            yield writer.writerow([_cell(v) for v in row])

    response = StreamingHttpResponse(generate(), content_type='text/csv; charset=utf-8')
    response['Content-Disposition'] = f'attachment; filename="{filename}"'
    return response


def _name(rng, kind, ext):
    return f'slms-{kind}-{rng.start:%Y%m%d}-{rng.end:%Y%m%d}.{ext}'


def bookings_csv(rng):
    rows = (Booking.objects.filter(created_at__gte=rng.start_dt, created_at__lt=rng.end_dt)
            .select_related('student', 'seat__zone').order_by('created_at')
            .values_list('pk', 'created_at', 'student__roll_no', 'student__name', 'student__branch',
                         'seat_id', 'seat__zone__name', 'status', 'checked_in_at', 'ended_at', 'end_reason')
            .iterator())

    def with_minutes():
        for row in rows:
            checked, ended = row[8], row[9]
            minutes = round((ended - checked).total_seconds() / 60) if checked and ended else ''
            yield (*row, minutes)

    return _stream_csv(_name(rng, 'bookings', 'csv'), [
        'booking_id', 'booked_at', 'roll_no', 'name', 'branch', 'seat', 'zone', 'status',
        'checked_in_at', 'ended_at', 'end_reason', 'minutes_in_library'], with_minutes())


def scans_csv(rng):
    rows = (ScanLog.objects.filter(scanned_at__gte=rng.start_dt, scanned_at__lt=rng.end_dt)
            .order_by('scanned_at')
            .values_list('scanned_at', 'event', 'result', 'reason', 'student_id', 'booking__seat_id',
                         'scanned_by__username', 'device').iterator())
    return _stream_csv(_name(rng, 'gate-scans', 'csv'), [
        'scanned_at', 'event', 'result', 'reason', 'roll_no', 'seat', 'scanned_by', 'device'], rows)


def audit_csv(rng):
    rows = (AuditEvent.objects.filter(at__gte=rng.start_dt, at__lt=rng.end_dt).order_by('at')
            .values_list('at', 'actor_label', 'action', 'target', 'details', 'ip').iterator())
    return _stream_csv(_name(rng, 'audit', 'csv'), ['at', 'actor', 'action', 'target', 'details', 'ip'], rows)


# --------------------------------------------------------------------------
# PDF
# --------------------------------------------------------------------------
def usage_pdf(rng, generated_by=''):
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    green = colors.HexColor('#17402f')
    line = colors.HexColor('#dde1da')
    styles = getSampleStyleSheet()
    h1 = ParagraphStyle('h1', parent=styles['Title'], alignment=0, textColor=green, fontSize=20, spaceAfter=4)
    h2 = ParagraphStyle('h2', parent=styles['Heading2'], textColor=green, spaceBefore=12, spaceAfter=6)
    body = ParagraphStyle('body', parent=styles['BodyText'], fontSize=9.5, leading=13)
    small = ParagraphStyle('small', parent=body, fontSize=8, textColor=colors.HexColor('#6f7873'))

    stats = analytics.period_stats(rng)
    zones = analytics.zone_utilisation(rng)
    heat = analytics.peak_hour_heatmap(rng)
    daily = analytics.daily_series(rng)
    from .forecast import model_summary
    model = model_summary()

    def table(data, widths, header=True, align_right_from=1):
        t = Table(data, colWidths=widths, hAlign='LEFT')
        style = [
            ('FONT', (0, 0), (-1, -1), 'Helvetica', 9),
            ('LINEBELOW', (0, 0), (-1, -1), 0.4, line),
            ('ALIGN', (align_right_from, 0), (-1, -1), 'RIGHT'),
            ('TOPPADDING', (0, 0), (-1, -1), 4), ('BOTTOMPADDING', (0, 0), (-1, -1), 4),
        ]
        if header:
            style += [('FONT', (0, 0), (-1, 0), 'Helvetica-Bold', 9),
                      ('LINEBELOW', (0, 0), (-1, 0), 1, green)]
        t.setStyle(TableStyle(style))
        return t

    story = [
        Paragraph('Library usage report', h1),
        Paragraph(f'Nava Nalanda Central Library, TIET Patiala. '
                  f'{rng.start:%d %b %Y} to {rng.end:%d %b %Y} ({rng.days} days).', body),
        Paragraph(f'Generated {timezone.localtime():%d %b %Y %H:%M}'
                  f'{" by " + generated_by if generated_by else ""} from SLMS.', small),
        Paragraph('Summary', h2),
        table([
            ['Bookings', f"{stats['bookings']:,}"],
            ['Checked in at the gate', f"{stats['check_ins']:,}"],
            ['No-shows released after 10 minutes', f"{stats['no_shows']:,} ({stats['no_show_rate_pct']}%)"],
            ['Cancelled by students', f"{stats['cancelled']:,}"],
            ['Sessions closed automatically', f"{stats['auto_closed']:,}"],
            ['Different students', f"{stats['unique_students']:,}"],
            ['Seat-hours used', f"{stats['seat_hours']:,}"],
            ['Average stay', f"{stats['avg_session_minutes'] or 0} min"],
            ['Waitlist joins', f"{stats['waitlist_joins']:,}"],
            ['Busiest zone (seat-hours)', stats['busiest_zone'] or '–'],
        ], [110 * mm, 50 * mm], header=False),
        Paragraph('Zone utilisation (opening hours)', h2),
        table([['Zone', 'Average', 'Peak hour']] + [
            [z['name'], f"{z['avg_pct']}%", f"{z['peak_pct']}%"] for z in zones],
            [90 * mm, 35 * mm, 35 * mm]),
    ]

    # Heatmap as a shaded table, 7:00–22:00
    hours = list(range(7, 23))
    peak = max(1, heat['max'])
    ramp = ['#f0f2ee', '#eaf1fb', '#bfd3f0', '#8db1e3', '#4f83cc', '#2563b8', '#173f78']
    data = [[''] + [f'{h}' for h in hours]]
    cell_styles = []
    for d, day in enumerate(heat['weekdays']):
        row = [day]
        for c, h in enumerate(hours):
            v = heat['grid'][d][h]
            row.append(str(v) if v else '')
            shade = ramp[0] if not v else ramp[min(6, 1 + int(v / peak * 5.999))]
            cell_styles.append(('BACKGROUND', (c + 1, d + 1), (c + 1, d + 1), colors.HexColor(shade)))
            if v and v / peak > 0.55:
                cell_styles.append(('TEXTCOLOR', (c + 1, d + 1), (c + 1, d + 1), colors.white))
        data.append(row)
    heat_table = Table(data, colWidths=[12 * mm] + [9.5 * mm] * len(hours), hAlign='LEFT')
    heat_table.setStyle(TableStyle([
        ('FONT', (0, 0), (-1, -1), 'Helvetica', 7), ('ALIGN', (1, 0), (-1, -1), 'CENTER'),
        ('GRID', (1, 1), (-1, -1), 0.8, colors.white),
    ] + cell_styles))
    peak_text = (f"Busiest slot: {heat['peak']['weekday']} {heat['peak']['hour']}:00, "
                 f"{heat['peak']['entries']} entries." if heat['peak'] else 'No entries in this range.')
    story += [Paragraph('Gate entries by weekday and hour', h2), Paragraph(peak_text, body), heat_table]

    busiest_days = sorted(daily, key=lambda d: -d['bookings'])[:7]
    story += [Paragraph('Busiest days', h2), table(
        [['Date', 'Bookings', 'Checked in', 'No-shows']] + [
            [date.fromisoformat(d['date']).strftime('%a %d %b %Y'), d['bookings'],
             d['check_ins'], d['no_shows']] for d in busiest_days],
        [60 * mm, 30 * mm, 30 * mm, 30 * mm])]

    if model:
        story += [Paragraph('Occupancy forecast model', h2), Paragraph(
            f"{model['algorithm']}, trained {timezone.localtime(datetime.fromisoformat(model['trained_at'])):%d %b %Y} "
            f"on {model['training_days']} days ({model['samples']:,} zone-hours). On the last "
            f"{model['holdout_days']} days it was off by {model['mae_pct']} percentage points on average, "
            f"against {model['baseline_mae_pct']} for a four-week average; {model['within_10_pct']}% of "
            f"hours were within 10 points, and {model['interval_coverage']}% of actual values fell inside "
            'the predicted 80% band.', body)]

    buffer = io.BytesIO()
    doc = SimpleDocTemplate(buffer, pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm,
                            topMargin=16 * mm, bottomMargin=16 * mm, title='SLMS usage report')
    doc.build(story + [Spacer(1, 6)])
    response = HttpResponse(buffer.getvalue(), content_type='application/pdf')
    response['Content-Disposition'] = f'attachment; filename="{_name(rng, "usage-report", "pdf")}"'
    return response

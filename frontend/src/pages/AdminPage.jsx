import { useMemo, useState } from 'react';
import { api, download } from '../api';
import { formatDateTime, formatTime, usePoll } from '../hooks';
import StaleBanner from '../components/StaleBanner';
import { AiBrief, IssuesPanel } from '../components/AdminSmart';
import ForecastChart from '../components/ForecastChart';

const HOURS = Array.from({ length: 16 }, (_, i) => i + 7); // 07:00–22:00
const HEAT_STEPS = ['#eaf1fb', '#bfd3f0', '#8db1e3', '#4f83cc', '#2563b8', '#173f78'];

function hourLabel(h) {
  const suffix = h < 12 ? 'am' : 'pm';
  const twelve = h % 12 === 0 ? 12 : h % 12;
  return `${twelve}${suffix}`;
}

function heatColor(value, max) {
  if (!value || !max) return 'var(--heat-zero)';
  const idx = Math.min(HEAT_STEPS.length - 1, Math.floor((value / max) * HEAT_STEPS.length));
  return HEAT_STEPS[idx];
}

function eventLabel(log) {
  if (log.result === 'rejected') return 'Rejected';
  return log.event === 'entry' ? 'Entry' : 'Exit';
}

function shortStamp(iso) {
  const d = new Date(iso);
  return d.toDateString() === new Date().toDateString() ? formatTime(iso) : formatDateTime(iso);
}

function Figure({
  value, label, note, text = false,
}) {
  return (
    <div className="figure">
      <span className={`figure-value ${text ? 'figure-text' : ''}`}>{value}</span>
      <span className="figure-label">{label}</span>
      {note && <span className="figure-note">{note}</span>}
    </div>
  );
}

function ZoneBars({ zones }) {
  const [focus, setFocus] = useState(null);
  return (
    <section className="panel">
      <h2>Occupancy by zone</h2>
      <ul className="legend legend-compact">
        <li>
          <i className="swatch bar-active" aria-hidden="true" />
          Occupied
        </li>
        <li>
          <i className="swatch bar-pending" aria-hidden="true" />
          Held for gate scan
        </li>
        <li>
          <i className="swatch bar-free" aria-hidden="true" />
          Free
        </li>
      </ul>
      <div className="zone-bars">
        {zones.map((z) => {
          const total = z.in_service || 1;
          const parts = [
            ['active', z.active, 'occupied'], ['pending', z.pending, 'held'], ['free', z.free, 'free'],
          ];
          return (
            <div className="zone-bar" key={z.code}>
              <div className="zone-bar-head">
                <span>{z.name}</span>
                <strong>{`${z.utilisation_pct}%`}</strong>
              </div>
              <div className="bar-track">
                {parts.filter(([, n]) => n > 0).map(([kind, n, word]) => (
                  <button
                    type="button"
                    key={kind}
                    className={`bar-seg bar-${kind}`}
                    style={{ flexGrow: n / total }}
                    aria-label={`${z.name}: ${n} ${word}`}
                    onMouseEnter={() => setFocus(`${z.name}: ${n} seats ${word}`)}
                    onFocus={() => setFocus(`${z.name}: ${n} seats ${word}`)}
                    onMouseLeave={() => setFocus(null)}
                    onBlur={() => setFocus(null)}
                  />
                ))}
              </div>
              <p className="zone-bar-nums">
                {`${z.active} occupied, ${z.pending} held, ${z.free} free of ${z.in_service}`}
                {z.unavailable > 0 && `, ${z.unavailable} out of service`}
              </p>
            </div>
          );
        })}
      </div>
      <p className="readout" aria-live="polite">{focus || 'Hover a bar segment for its count.'}</p>
    </section>
  );
}

function Heatmap({ heatmap }) {
  const [focus, setFocus] = useState(null);
  const max = Math.max(1, ...heatmap.grid.flatMap((row) => HOURS.map((h) => row[h])));
  return (
    <section className="panel panel-wide">
      <h2>Peak hours</h2>
      <p className="panel-sub">
        {heatmap.peak
          ? `Busiest slot: ${heatmap.peak.weekday} around ${hourLabel(heatmap.peak.hour)}, ${heatmap.peak.entries} entries.`
          : 'No gate entries recorded yet.'}
      </p>
      <div className="heatmap" role="grid" aria-label="Gate entries by weekday and hour">
        <div className="heat-row heat-head" role="row">
          <span role="columnheader" aria-label="Day" />
          {HOURS.map((h) => <span role="columnheader" key={h}>{h % 3 === 1 ? hourLabel(h) : ''}</span>)}
        </div>
        {heatmap.weekdays.map((day, d) => (
          <div className="heat-row" role="row" key={day}>
            <span role="rowheader">{day}</span>
            {HOURS.map((h) => {
              const v = heatmap.grid[d][h];
              const text = `${day} ${hourLabel(h)}: ${v} ${v === 1 ? 'entry' : 'entries'}`;
              return (
                <button
                  type="button"
                  role="gridcell"
                  key={h}
                  className="heat-cell"
                  style={{ background: heatColor(v, max) }}
                  aria-label={text}
                  onMouseEnter={() => setFocus(text)}
                  onFocus={() => setFocus(text)}
                  onMouseLeave={() => setFocus(null)}
                  onBlur={() => setFocus(null)}
                />
              );
            })}
          </div>
        ))}
      </div>
      <div className="heat-scale" aria-hidden="true">
        <span>Fewer</span>
        {HEAT_STEPS.map((c) => <i key={c} style={{ background: c }} />)}
        <span>More entries</span>
      </div>
      <p className="readout" aria-live="polite">{focus || 'Hover a cell for the number of entries.'}</p>
    </section>
  );
}

function WaitlistTrend({ series }) {
  const [focus, setFocus] = useState(null);
  const max = Math.max(1, ...series.map((s) => s.joins));
  return (
    <div className="trend">
      <h3>Waitlist joins per day</h3>
      <div className="trend-bars" style={{ gridTemplateColumns: `repeat(${series.length}, minmax(0, 1fr))` }}>
        {series.map((s) => {
          const day = new Date(`${s.date}T00:00:00`).toLocaleDateString('en-IN', { day: 'numeric', month: 'short' });
          const text = `${day}: ${s.joins} joined`;
          return (
            <button
              type="button"
              key={s.date}
              className="trend-bar"
              aria-label={text}
              onMouseEnter={() => setFocus(text)}
              onFocus={() => setFocus(text)}
              onMouseLeave={() => setFocus(null)}
              onBlur={() => setFocus(null)}
            >
              <span style={{ height: `${Math.max(2, (s.joins / max) * 100)}%` }} />
            </button>
          );
        })}
      </div>
      <p className="readout">{focus || `${series.reduce((a, s) => a + s.joins, 0)} joins in ${series.length} day${series.length === 1 ? '' : 's'}.`}</p>
    </div>
  );
}

function localIso(date) {
  const offset = date.getTimezoneOffset() * 60000;
  return new Date(date.getTime() - offset).toISOString().slice(0, 10);
}

const PRESETS = [
  { id: 'today', label: 'Today', days: 1 },
  { id: '7', label: '7 days', days: 7 },
  { id: '28', label: '28 days', days: 28 },
  { id: '90', label: '90 days', days: 90 },
];

function presetRange(days) {
  const to = new Date();
  const from = new Date();
  from.setDate(to.getDate() - (days - 1));
  return { from: localIso(from), to: localIso(to) };
}

const EXPORTS = [
  { name: 'usage.pdf', label: 'Usage report (PDF)' },
  { name: 'bookings.csv', label: 'Bookings (CSV)' },
  { name: 'scans.csv', label: 'Gate scans (CSV)' },
  { name: 'audit.csv', label: 'Audit log (CSV)' },
];

function RangeBar({
  range, preset, onPreset, onCustom,
}) {
  const [busy, setBusy] = useState(null);
  const [error, setError] = useState(null);
  const query = `from=${range.from}&to=${range.to}`;

  const get = async (name) => {
    setBusy(name);
    setError(null);
    try {
      await download(`/admin/reports/${name}?${query}`);
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(null);
    }
  };

  return (
    <div className="range-bar">
      <div className="seg" role="group" aria-label="Report period">
        {PRESETS.map((p) => (
          <button key={p.id} type="button" aria-pressed={preset === p.id} onClick={() => onPreset(p)}>{p.label}</button>
        ))}
      </div>
      <div className="range-dates">
        <label htmlFor="range-from">From</label>
        <input id="range-from" type="date" value={range.from} max={range.to} onChange={(e) => onCustom({ ...range, from: e.target.value })} />
        <label htmlFor="range-to">to</label>
        <input id="range-to" type="date" value={range.to} min={range.from} max={localIso(new Date())} onChange={(e) => onCustom({ ...range, to: e.target.value })} />
      </div>
      <div className="exports">
        {EXPORTS.map((e) => (
          <button key={e.name} type="button" className="btn-quiet btn-small" disabled={busy === e.name} onClick={() => get(e.name)}>
            {busy === e.name ? 'Preparing…' : e.label}
          </button>
        ))}
      </div>
      {error && <p className="form-error">{error}</p>}
    </div>
  );
}

function DailyChart({ daily }) {
  const [focus, setFocus] = useState(null);
  const max = Math.max(1, ...daily.map((d) => d.bookings));
  const step = Math.max(1, Math.ceil(daily.length / 10));
  const fmt = (iso) => new Date(`${iso}T00:00:00`).toLocaleDateString('en-IN', { day: 'numeric', month: 'short' });
  return (
    <section className="panel panel-wide">
      <h2>Bookings per day</h2>
      <ul className="legend legend-compact">
        <li>
          <i className="swatch bar-active" aria-hidden="true" />
          Checked in
        </li>
        <li>
          <i className="swatch bar-pending" aria-hidden="true" />
          No-show, released after 10 min
        </li>
        <li>
          <i className="swatch bar-other" aria-hidden="true" />
          Cancelled or still open
        </li>
      </ul>
      <div className="daily" style={{ gridTemplateColumns: `repeat(${daily.length}, minmax(0, 1fr))` }}>
        {daily.map((d) => {
          const other = Math.max(0, d.bookings - d.check_ins - d.no_shows);
          const text = `${fmt(d.date)}: ${d.bookings} bookings, ${d.check_ins} checked in, ${d.no_shows} no-shows`;
          return (
            <button
              type="button"
              key={d.date}
              className="daily-col"
              aria-label={text}
              onMouseEnter={() => setFocus(text)}
              onFocus={() => setFocus(text)}
              onMouseLeave={() => setFocus(null)}
              onBlur={() => setFocus(null)}
            >
              <span className="daily-stack" style={{ height: `${(d.bookings / max) * 100}%` }}>
                {other > 0 && <span className="bar-other" style={{ flexGrow: other }} />}
                {d.no_shows > 0 && <span className="bar-pending" style={{ flexGrow: d.no_shows }} />}
                {d.check_ins > 0 && <span className="bar-active" style={{ flexGrow: d.check_ins }} />}
              </span>
            </button>
          );
        })}
      </div>
      <div className="daily-axis" style={{ gridTemplateColumns: `repeat(${daily.length}, minmax(0, 1fr))` }} aria-hidden="true">
        {daily.map((d, i) => <span key={d.date}>{i % step === 0 ? fmt(d.date) : ''}</span>)}
      </div>
      <p className="readout" aria-live="polite">{focus || `Peak day: ${max} bookings. Hover a day for details.`}</p>
    </section>
  );
}

function ZoneAverages({ rows }) {
  return (
    <section className="panel">
      <h2>Average use by zone</h2>
      <p className="panel-sub">Share of seats in use per opening hour, over the selected period.</p>
      <table className="compact">
        <thead>
          <tr>
            <th scope="col">Zone</th>
            <th scope="col">Average</th>
            <th scope="col">Busiest hour</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((z) => (
            <tr key={z.code}>
              <td>{z.name}</td>
              <td>
                <span className="meter" aria-hidden="true"><span style={{ width: `${z.avg_pct}%` }} /></span>
                {`${Math.round(z.avg_pct)}%`}
              </td>
              <td>{`${Math.round(z.peak_pct)}%`}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  );
}

const FEATURE_NAMES = {
  avg_4w: 'Same hour, last 4 weeks',
  lag_7d: 'Same hour last week',
  hour: 'Time of day',
  exam: 'Exam period',
  weekday: 'Day of week',
  weekend: 'Weekend',
  zone: 'Zone',
};

function ForecastBoard({ onTrained }) {
  const { data, reload } = usePoll('/forecast/', { interval: 300000, live: ['dashboard'], liveInterval: 300000 });
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState(null);
  const model = data?.model;

  const retrain = async () => {
    setBusy(true);
    setMessage(null);
    try {
      const result = await api('/admin/forecast/train/', { method: 'POST' });
      setMessage(`Retrained. Typical error now ${result.mae_pct} points.`);
      reload();
      onTrained();
    } catch (err) {
      setMessage(err.message);
    } finally {
      setBusy(false);
    }
  };

  if (!data) return <section className="panel panel-wide"><p className="muted">Loading the forecast…</p></section>;
  return (
    <section className="panel panel-wide">
      <div className="forecast-head">
        <h2>Today: forecast against actual</h2>
        <button type="button" className="btn-quiet btn-small" disabled={busy} onClick={retrain}>
          {busy ? 'Training…' : 'Retrain model'}
        </button>
      </div>
      {data.is_exam_day && <p className="panel-sub">Exam period: the model expects higher demand.</p>}
      <div className="fc-multiples">
        {data.zones.map((z) => (
          <div key={z.code}>
            <h3>{z.name}</h3>
            <ForecastChart zone={z} currentHour={data.current_hour} compact />
          </div>
        ))}
      </div>
      <ul className="legend legend-compact fc-legend">
        <li>
          <i className="swatch fc-key-bar" aria-hidden="true" />
          Forecast, % of seats
        </li>
        <li>
          <i className="fc-key-band" aria-hidden="true" />
          Likely range (80%)
        </li>
        <li>
          <i className="fc-key-dot" aria-hidden="true" />
          Actual
        </li>
      </ul>
      {model ? (
        <div className="model-card">
          <dl>
            <div>
              <dt>Typical error</dt>
              <dd>{`${model.mae_pct} pts`}</dd>
            </div>
            <div>
              <dt>Simple 4-week average</dt>
              <dd>{`${model.baseline_mae_pct} pts`}</dd>
            </div>
            <div>
              <dt>Hours within ±10 pts</dt>
              <dd>{`${model.within_10_pct}%`}</dd>
            </div>
            <div>
              <dt>Actuals inside the range</dt>
              <dd>{`${model.interval_coverage}%`}</dd>
            </div>
          </dl>
          <p className="muted">
            {`Tested on the last ${model.holdout_days} days it had not seen. Trained ${formatDateTime(model.trained_at)} on ${model.training_days} days (${model.samples.toLocaleString('en-IN')} zone-hours). What drives it: `}
            {Object.entries(model.feature_importance).slice(0, 3).map(([k, v]) => `${FEATURE_NAMES[k] || k} ${Math.round(v * 100)}%`).join(', ')}
            .
          </p>
        </div>
      ) : <p className="muted">No model yet: forecasts use recent averages until two weeks of history exist.</p>}
      {message && <p className="form-ok" role="status">{message}</p>}
    </section>
  );
}

export default function AdminPage() {
  const [preset, setPreset] = useState('28');
  const [range, setRange] = useState(() => presetRange(28));
  const path = useMemo(() => `/admin/dashboard/?from=${range.from}&to=${range.to}`, [range]);
  const {
    data, error, loading, updatedAt, reload,
  } = usePoll(path, {
    interval: 5000, cacheKey: 'slms.dashboard', live: ['dashboard', 'scan'], liveInterval: 30000,
  });
  const [message, setMessage] = useState(null);

  const release = async (seatId) => {
    // eslint-disable-next-line no-alert
    if (!window.confirm(`Release seat ${seatId}? The student's pass stops working.`)) return;
    try {
      await api(`/admin/seats/${seatId}/release/`, { method: 'POST' });
      setMessage(`Seat ${seatId} released.`);
      reload();
    } catch (err) {
      setMessage(err.message);
    }
  };

  if (loading && !data) return <p className="page-loading">Loading the dashboard…</p>;
  if (!data) return <p className="form-error" role="alert">{error?.message}</p>;
  const {
    summary, today, zones, heatmap, waitlist, waitlist_trend: trend, recent_scans: scans,
    active_sessions: sessions, anomalies, scheduler, period, daily, zone_utilisation: zoneAvg,
  } = data;

  return (
    <div className="admin-page">
      <StaleBanner error={error && error.status !== 400 ? error : null} updatedAt={updatedAt} />
      <div className="admin-head">
        <h1 className="page-title">Library dashboard</h1>
        <p className={`health ${scheduler.healthy ? 'health-ok' : 'health-bad'}`}>
          <i aria-hidden="true" />
          {scheduler.healthy
            ? `Auto-release running, last sweep ${scheduler.seconds_since_run}s ago`
            : `Auto-release needs attention: ${scheduler.message}`}
        </p>
      </div>
      {message && <p className="form-ok" role="status">{message}</p>}

      <AiBrief />

      <h2 className="section-title">Right now</h2>
      <section className="figures" aria-label="Right now">
        <Figure value={`${summary.utilisation_pct}%`} label="Seats in use" note={`${summary.active + summary.pending} of ${summary.in_service}`} />
        <Figure value={summary.active} label="Checked in" />
        <Figure value={summary.pending} label="Held for gate scan" />
        <Figure value={summary.free} label="Free now" />
        <Figure value={today.bookings} label="Bookings today" note={`${today.check_ins} checked in`} />
        <Figure value={today.no_shows} label="No-shows today" note={`${today.no_show_rate_pct}% of today's bookings`} />
      </section>

      {anomalies.length > 0 && (
        <div className="callout callout-warn" role="status">
          <strong>Possible pass sharing.</strong>
          {` ${anomalies.map((a) => `${a.name} (${a.roll_no}): ${a.rejected_scans} rejected scans`).join('; ')} in the last hour. Review in the scan log.`}
        </div>
      )}

      <div className="admin-grid">
        <IssuesPanel onChanged={reload} />
        <ZoneBars zones={zones} />
        <section className="panel">
          <h2>{`Open bookings (${sessions.length})`}</h2>
          <div className="table-scroll">
            <table className="compact">
              <thead>
                <tr>
                  <th scope="col">Seat</th>
                  <th scope="col">Student</th>
                  <th scope="col">Status</th>
                  <th scope="col"><span className="sr-only">Actions</span></th>
                </tr>
              </thead>
              <tbody>
                {sessions.map((s) => (
                  <tr key={s.booking_id}>
                    <td>{s.seat_id}</td>
                    <td>{`${s.name} (${s.roll_no})`}</td>
                    <td>
                      <span className={`tag tag-${s.status}`}>
                        {s.status === 'active' ? `In since ${formatTime(s.checked_in_at)}` : `Held until ${formatTime(s.entry_deadline)}`}
                      </span>
                    </td>
                    <td><button type="button" className="btn-quiet btn-small" onClick={() => release(s.seat_id)}>Release</button></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
        <ForecastBoard onTrained={reload} />
      </div>

      <h2 className="section-title">Reports</h2>
      <RangeBar
        range={range}
        preset={preset}
        onPreset={(p) => { setPreset(p.id); setRange(presetRange(p.days)); }}
        onCustom={(r) => { if (r.from && r.to && r.from <= r.to) { setPreset(null); setRange(r); } }}
      />
      {error?.status === 400 && <p className="form-error">{error.message}</p>}
      <section className="figures" aria-label="Selected period">
        <Figure value={period.bookings.toLocaleString('en-IN')} label="Bookings" note={`${period.unique_students} different students`} />
        <Figure value={`${period.no_show_rate_pct}%`} label="No-show rate" note={`${period.no_shows} released after 10 min`} />
        <Figure value={period.avg_session_minutes != null ? `${period.avg_session_minutes} min` : '–'} label="Average stay" />
        <Figure value={period.seat_hours.toLocaleString('en-IN')} label="Seat-hours used" />
        <Figure value={period.waitlist_joins} label="Waitlist joins" />
        <Figure value={period.busiest_zone || '–'} label="Busiest zone" text />
      </section>

      <div className="admin-grid">
        <DailyChart daily={daily} />
        <Heatmap heatmap={heatmap} />
        <ZoneAverages rows={zoneAvg} />
        <section className="panel">
          <h2>{`Waitlist (${waitlist.length} waiting now)`}</h2>
          {waitlist.length === 0 ? <p className="muted">Nobody is waiting right now.</p> : (
            <table className="compact">
              <thead>
                <tr>
                  <th scope="col">#</th>
                  <th scope="col">Student</th>
                  <th scope="col">Zone</th>
                  <th scope="col">Since</th>
                </tr>
              </thead>
              <tbody>
                {waitlist.slice(0, 8).map((w) => (
                  <tr key={w.id}>
                    <td>{w.position}</td>
                    <td>{`${w.name} (${w.roll_no})`}</td>
                    <td>{w.zone}</td>
                    <td>{formatTime(w.joined_at)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
          <WaitlistTrend series={trend} />
        </section>
        <section className="panel panel-wide">
          <h2>Latest gate scans</h2>
          <ul className="scan-log scan-log-admin">
            {scans.map((s) => (
              <li key={s.id} className={s.result === 'accepted' ? 'log-ok' : 'log-no'}>
                <time dateTime={s.scanned_at}>{shortStamp(s.scanned_at)}</time>
                <span>{`${eventLabel(s)}${s.seat_id ? ` ${s.seat_id}` : ''}`}</span>
                <span className="muted">{s.result === 'rejected' ? s.reason : `${s.name || ''} ${s.roll_no || ''}`}</span>
              </li>
            ))}
          </ul>
          <p className="muted">
            Seats, books, exam periods and student records are managed in the
            {' '}
            <a href="/admin/" target="_blank" rel="noreferrer">Django admin</a>
            .
          </p>
        </section>
      </div>
    </div>
  );
}

import { useEffect, useState } from 'react';
import { api } from '../api';

const fmtWeek = (iso) => new Date(iso).toLocaleDateString('en-IN', { day: 'numeric', month: 'short' });
const fmtDay = (iso) => new Date(iso).toLocaleDateString('en-IN', { weekday: 'short', day: 'numeric', month: 'short' });

function WeeklyChart({ weeks }) {
  const [focus, setFocus] = useState(null);
  const max = Math.max(5, ...weeks.map((w) => w.hours));
  const top = Math.ceil(max / 5) * 5;
  return (
    <div className="wk">
      <div className="wk-plot" role="group" aria-label="Hours studied per week, last 8 weeks">
        <span className="wk-grid" style={{ bottom: '50%' }}><i>{top / 2}</i></span>
        <span className="wk-grid" style={{ bottom: '100%' }}><i>{`${top} h`}</i></span>
        {weeks.map((w, i) => {
          const label = `Week of ${fmtWeek(w.week_start)}: ${w.hours} h`;
          const current = i === weeks.length - 1;
          return (
            <button
              key={w.week_start}
              type="button"
              className={`wk-col ${current ? 'wk-now' : ''}`}
              aria-label={label}
              onMouseEnter={() => setFocus(label)}
              onFocus={() => setFocus(label)}
              onMouseLeave={() => setFocus(null)}
              onBlur={() => setFocus(null)}
            >
              <span className="wk-bar" style={{ height: `${(w.hours / top) * 100}%` }} />
              <span className="wk-x">{current ? 'This wk' : fmtWeek(w.week_start)}</span>
            </button>
          );
        })}
      </div>
      <p className="readout" aria-live="polite">{focus || 'Hover a week for its hours.'}</p>
    </div>
  );
}

function Calendar({ days }) {
  const [focus, setFocus] = useState(null);
  const level = (h) => [0, 1.5, 3, 5].filter((t) => h > t).length;
  return (
    <div>
      <div className="cal" role="group" aria-label="Study hours per day, last 5 weeks">
        {days.map((d) => {
          const label = `${fmtDay(d.date)}: ${d.hours ? `${d.hours} h` : 'no session'}`;
          return (
            <button
              key={d.date}
              type="button"
              className={`cal-cell cal-${level(d.hours)}`}
              aria-label={label}
              onMouseEnter={() => setFocus(label)}
              onFocus={() => setFocus(label)}
              onMouseLeave={() => setFocus(null)}
              onBlur={() => setFocus(null)}
            />
          );
        })}
      </div>
      <div className="cal-key" aria-hidden="true">
        <span>Less</span>
        {[0, 1, 2, 3, 4].map((l) => <i key={l} className={`cal-cell cal-${l}`} />)}
        <span>More</span>
      </div>
      <p className="readout" aria-live="polite">{focus || 'Each square is one day, oldest first.'}</p>
    </div>
  );
}

export default function InsightsPage() {
  const [data, setData] = useState(null);
  const [error, setError] = useState(null);
  const [tip, setTip] = useState(null);
  const [tipBusy, setTipBusy] = useState(false);

  useEffect(() => {
    api('/smart/insights/').then(setData).catch(setError);
    api('/smart/insights/tip/').then(setTip).catch(() => {});
  }, []);

  const newTip = async () => {
    setTipBusy(true);
    try { setTip(await api('/smart/insights/tip/?refresh=1')); } catch { /* keep the old tip */ }
    setTipBusy(false);
  };

  if (error) return <p className="form-error" role="alert">{error.message}</p>;
  if (!data) return <p className="page-loading">Adding up your hours…</p>;
  const {
    totals, streak, habits, badges, weekly, calendar,
  } = data;
  const delta = totals.this_week_hours - totals.last_week_hours;

  return (
    <div className="insights-page">
      <h1 className="page-title">Your study insights</h1>
      <p className="lede">Worked out from your check-in and exit scans. Only you can see this page.</p>

      <section className="figures" aria-label="Summary">
        <div className="figure">
          <span className="figure-value">{`${totals.this_week_hours} h`}</span>
          <span className="figure-label">This week</span>
          <span className="figure-note">
            {totals.last_week_hours || totals.this_week_hours
              ? `${delta >= 0 ? '+' : '−'}${Math.abs(delta).toFixed(1)} h vs last week`
              : 'No sessions yet'}
          </span>
        </div>
        <div className="figure">
          <span className="figure-value">{`${streak.current} day${streak.current === 1 ? '' : 's'}`}</span>
          <span className="figure-label">Current streak</span>
          <span className="figure-note">{`Best: ${streak.longest} days`}</span>
        </div>
        <div className="figure">
          <span className="figure-value">{`${totals.hours} h`}</span>
          <span className="figure-label">Total in the library</span>
          <span className="figure-note">{`${totals.sessions} sessions, avg ${totals.avg_session_hours} h`}</span>
        </div>
        <div className="figure">
          <span className="figure-value">{data.percentile_this_month == null ? '—' : `Top ${Math.max(1, 100 - data.percentile_this_month)}%`}</span>
          <span className="figure-label">This month on campus</span>
          <span className="figure-note">
            {data.percentile_this_month == null ? 'Not enough data yet' : `More hours than ${data.percentile_this_month}% of students`}
          </span>
        </div>
      </section>

      {tip && (
        <section className="tip-card" aria-label="Study tip">
          <div>
            <h2>Tip for you</h2>
            <p>{tip.tip}</p>
            <p className="tip-source">{tip.source === 'rules' ? 'Based on your stats' : 'Written by AI from your stats'}</p>
          </div>
          <button type="button" className="btn-quiet btn-small" disabled={tipBusy} onClick={newTip}>
            {tipBusy ? 'Thinking…' : 'Another tip'}
          </button>
        </section>
      )}

      <div className="admin-grid">
        <section className="panel">
          <h2>Hours per week</h2>
          <WeeklyChart weeks={weekly} />
        </section>
        <section className="panel">
          <h2>Last 5 weeks</h2>
          <Calendar days={calendar} />
        </section>
        <section className="panel">
          <h2>Your habits</h2>
          <dl className="habits">
            <div>
              <dt>Favourite zone</dt>
              <dd>{habits.favourite_zone || '—'}</dd>
            </div>
            <div>
              <dt>Usual arrival</dt>
              <dd>{habits.avg_arrival || '—'}</dd>
            </div>
            <div>
              <dt>Longest session</dt>
              <dd>{`${totals.longest_session_hours} h`}</dd>
            </div>
            <div>
              <dt>Missed QR scans (last 10)</dt>
              <dd className={habits.missed_qr_last_10 >= 2 ? 'count-full' : ''}>{habits.missed_qr_last_10}</dd>
            </div>
          </dl>
          {habits.zone_hours.length > 0 && (
            <ul className="zone-hours">
              {habits.zone_hours.map((z) => (
                <li key={z.zone}>
                  <span>{z.zone}</span>
                  <span className="zone-hours-bar"><i style={{ width: `${(z.hours / habits.zone_hours[0].hours) * 100}%` }} /></span>
                  <span>{`${z.hours} h`}</span>
                </li>
              ))}
            </ul>
          )}
        </section>
        <section className="panel">
          <h2>{`Badges · ${data.badges_earned} of ${badges.length}`}</h2>
          <ul className="badges">
            {badges.map((b) => (
              <li key={b.code} className={b.earned ? 'badge-on' : ''}>
                <span className="badge-medal" aria-hidden="true">{b.earned ? '★' : '☆'}</span>
                <span>
                  <strong>{b.title}</strong>
                  <small>{b.description}</small>
                  {!b.earned && (
                    <span className="meter" role="progressbar" aria-label={`${b.title} progress`} aria-valuemin={0} aria-valuemax={b.target} aria-valuenow={b.progress}>
                      <i style={{ width: `${(b.progress / b.target) * 100}%` }} />
                    </span>
                  )}
                </span>
              </li>
            ))}
          </ul>
        </section>
      </div>
    </div>
  );
}

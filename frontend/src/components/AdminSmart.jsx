import { useCallback, useEffect, useState } from 'react';
import { api } from '../api';
import { formatDateTime, formatTime } from '../hooks';

function modelName(source) {
  return source.replace(/:free$/, '').split('/').pop();
}

/** AI-written daily brief: headline, insights and recommended actions. */
export function AiBrief() {
  const [brief, setBrief] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);

  const load = useCallback(async (refresh = false) => {
    setBusy(true);
    try {
      setBrief(await api(`/smart/admin/brief/${refresh ? '?refresh=1' : ''}`));
      setError(null);
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  }, []);
  useEffect(() => { load(); }, [load]);

  if (!brief) {
    return (
      <section className="brief brief-loading" aria-busy="true">
        <p>{error || 'Writing today’s brief…'}</p>
      </section>
    );
  }
  return (
    <section className="brief" aria-label="Daily brief">
      <div className="brief-top">
        <p className="brief-kicker">
          {brief.source === 'rules' ? 'Daily brief' : 'AI daily brief'}
          <span>{` · ${formatTime(brief.generated_at)}`}</span>
        </p>
        <button type="button" className="btn-quiet btn-small on-dark" disabled={busy} onClick={() => load(true)}>
          {busy ? 'Refreshing…' : 'Refresh'}
        </button>
      </div>
      <h2>{brief.headline}</h2>
      <div className="brief-cols">
        <ul>
          {brief.insights.map((i) => <li key={i}>{i}</li>)}
        </ul>
        <div>
          <h3>Recommended</h3>
          <ol>
            {brief.actions.map((a) => <li key={a}>{a}</li>)}
          </ol>
        </div>
      </div>
      <p className="brief-source">
        {brief.source === 'rules'
          ? 'Generated from live data (AI unavailable right now).'
          : `Written by ${modelName(brief.source)} from live data. Check numbers before acting.`}
      </p>
    </section>
  );
}

const STATUS = { open: 'Open', in_progress: 'In progress', resolved: 'Resolved' };

/** Student issue reports with AI triage; resolve or take a seat out of service. */
export function IssuesPanel({ onChanged }) {
  const [items, setItems] = useState(null);
  const [filter, setFilter] = useState('open');
  const [busy, setBusy] = useState(null);
  const [note, setNote] = useState(null);

  const load = useCallback(() => api(`/smart/issues/?status=${filter}`).then(setItems).catch(() => setItems([])), [filter]);
  useEffect(() => {
    load();
    const id = window.setInterval(load, 20000);
    return () => window.clearInterval(id);
  }, [load]);

  const update = async (issue, body) => {
    setBusy(issue.id);
    try {
      await api(`/smart/issues/${issue.id}/`, { method: 'PATCH', body });
      await load();
    } catch (err) {
      setNote(err.message);
    } finally {
      setBusy(null);
    }
  };

  const disableSeat = async (issue) => {
    setBusy(issue.id);
    try {
      await api(`/admin/seats/${issue.seat}/`, { method: 'PATCH', body: { is_active: false } });
      setNote(`Seat ${issue.seat} taken out of service.`);
      await load();
      onChanged?.();
    } catch (err) {
      setNote(err.message);
    } finally {
      setBusy(null);
    }
  };

  const counts = (items || []).reduce((acc, i) => ({ ...acc, [i.priority]: (acc[i.priority] || 0) + 1 }), {});
  return (
    <section className="panel panel-wide" id="issues">
      <div className="issues-head">
        <div>
          <h2>Issue reports</h2>
          <p className="panel-sub">
            Sorted and prioritised automatically from what students write.
            {filter === 'open' && items && ` ${counts.high || 0} high, ${counts.medium || 0} medium, ${counts.low || 0} low.`}
          </p>
        </div>
        <div className="seg" role="group" aria-label="Show">
          {[['open', 'Open'], ['resolved', 'Resolved']].map(([key, label]) => (
            <button key={key} type="button" aria-pressed={filter === key} onClick={() => setFilter(key)}>{label}</button>
          ))}
        </div>
      </div>
      {note && <p className="form-ok" role="status">{note}</p>}
      {items && items.length === 0 && <p className="muted">{filter === 'open' ? 'No open reports.' : 'Nothing resolved yet.'}</p>}
      <ul className="issue-list">
        {(items || []).map((i) => (
          <li key={i.id} className={`issue issue-${i.priority}`}>
            <div className="issue-head">
              <strong>
                <span className={`prio prio-${i.priority}`}>{i.priority}</span>
                {i.summary || i.text}
              </strong>
              <span className={`issue-status issue-status-${i.status}`}>{STATUS[i.status]}</span>
            </div>
            <p className="issue-text">{`“${i.text}”`}</p>
            <p className="muted">
              {`${i.category_label}${i.seat ? ` · seat ${i.seat}` : ''} · ${i.reporter_name || 'unknown'} · ${formatDateTime(i.created_at)} · triaged by ${i.triaged_by === 'rules' ? 'keyword rules' : modelName(i.triaged_by)}`}
            </p>
            {i.suggested_action && i.status !== 'resolved' && <p className="issue-suggest">{`Suggested: ${i.suggested_action}`}</p>}
            {i.status !== 'resolved' && (
              <div className="issue-actions">
                {i.status === 'open' && (
                  <button type="button" className="btn-quiet btn-small" disabled={busy === i.id} onClick={() => update(i, { status: 'in_progress' })}>
                    Mark in progress
                  </button>
                )}
                <button type="button" className="btn-secondary btn-small" disabled={busy === i.id} onClick={() => update(i, { status: 'resolved' })}>
                  Resolve
                </button>
                {i.seat && i.seat_active && ['seat', 'power', 'safety'].includes(i.category) && (
                  <button type="button" className="btn-quiet btn-small" disabled={busy === i.id} onClick={() => disableSeat(i)}>
                    {`Take ${i.seat} out of service`}
                  </button>
                )}
              </div>
            )}
          </li>
        ))}
      </ul>
    </section>
  );
}

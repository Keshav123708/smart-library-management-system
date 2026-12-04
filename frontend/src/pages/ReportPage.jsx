import { useEffect, useState } from 'react';
import { api } from '../api';
import { formatDateTime } from '../hooks';

const STATUS = { open: 'Open', in_progress: 'Being fixed', resolved: 'Resolved' };

export default function ReportPage() {
  const [text, setText] = useState('');
  const [seat, setSeat] = useState('');
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState(null);
  const [items, setItems] = useState([]);

  const load = () => api('/smart/issues/').then(setItems).catch(() => {});
  useEffect(() => {
    load();
    // Pre-fill the seat you are sitting at.
    api('/bookings/current/').then((d) => { if (d.booking) setSeat(d.booking.seat_id); }).catch(() => {});
  }, []);

  const submit = async (e) => {
    e.preventDefault();
    setBusy(true);
    setMessage(null);
    try {
      const issue = await api('/smart/issues/', { method: 'POST', body: { text, seat_id: seat } });
      setMessage({
        kind: 'ok',
        text: `Thanks, sent to library staff as “${issue.category_label}” (${issue.priority} priority).`,
      });
      setText('');
      load();
      // AI triage may refine the label a few seconds later.
      window.setTimeout(load, 6000);
    } catch (err) {
      setMessage({ kind: 'error', text: err.message });
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="report-page">
      <h1 className="page-title">Report a problem</h1>
      <p className="lede">
        Broken chair, dead charging point, noise, AC, Wi-Fi? Describe it in your own words.
        It is sorted and prioritised automatically and goes straight to library staff.
      </p>
      <form className="narrow-form report-form" onSubmit={submit}>
        <label htmlFor="issue-text">What is wrong?</label>
        <textarea
          id="issue-text"
          rows={4}
          required
          minLength={5}
          maxLength={1000}
          value={text}
          placeholder="e.g. The charging socket at my desk is not working"
          onChange={(e) => setText(e.target.value)}
        />
        <label htmlFor="issue-seat">Seat (optional)</label>
        <input
          id="issue-seat"
          value={seat}
          maxLength={10}
          placeholder="e.g. A12"
          onChange={(e) => setSeat(e.target.value.toUpperCase())}
        />
        <button type="submit" className="btn-primary" disabled={busy || text.trim().length < 5}>
          {busy ? 'Sending…' : 'Send report'}
        </button>
        {message && <p className={message.kind === 'ok' ? 'form-ok' : 'form-error'} role="status">{message.text}</p>}
      </form>

      {items.length > 0 && (
        <section className="history">
          <h2>Your reports</h2>
          <ul className="issue-list">
            {items.map((i) => (
              <li key={i.id} className={`issue issue-${i.priority}`}>
                <div className="issue-head">
                  <strong>{i.summary || i.text}</strong>
                  <span className={`issue-status issue-status-${i.status}`}>{STATUS[i.status]}</span>
                </div>
                <p className="muted">
                  {`${i.category_label} · ${i.priority} priority${i.seat ? ` · seat ${i.seat}` : ''} · ${formatDateTime(i.created_at)}`}
                </p>
                {i.resolution_note && <p>{`Staff note: ${i.resolution_note}`}</p>}
              </li>
            ))}
          </ul>
        </section>
      )}
    </div>
  );
}

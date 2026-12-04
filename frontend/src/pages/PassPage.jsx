import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { api } from '../api';
import FocusTimer from '../components/FocusTimer';
import {
  formatClock, formatDateTime, formatTime, useCountdown, usePoll,
} from '../hooks';

const END_TEXT = {
  qr_expired: 'expired because the QR was not scanned at the gate within 10 minutes',
  exited: 'ended when you scanned out at the gate',
  cancelled: 'was cancelled',
  session_timeout: 'was closed automatically at the session limit or closing time',
  admin: 'was released by library staff',
};

function outcome(booking) {
  if (booking.status === 'released') return booking.end_reason_display;
  return booking.status === 'active' ? 'Checked in' : 'Awaiting gate scan';
}

function EntryCountdown({ booking, serverTime, onExpired }) {
  const left = useCountdown(booking.entry_deadline, serverTime);
  const total = (new Date(booking.entry_deadline) - new Date(booking.created_at)) / 1000;
  useEffect(() => { if (left === 0) onExpired(); }, [left, onExpired]);
  const pct = total ? Math.max(0, Math.min(100, (left / total) * 100)) : 0;
  return (
    <div className={`countdown ${left < 120 ? 'countdown-low' : ''}`}>
      <p>
        <span className="countdown-time">{formatClock(left)}</span>
        {' '}
        left to scan in at the gate
      </p>
      <div className="countdown-bar" role="progressbar" aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.round(pct)} aria-label="Time left on your hold">
        <span style={{ width: `${pct}%` }} />
      </div>
    </div>
  );
}

export default function PassPage() {
  const {
    data, error, loading, reload,
  } = usePoll('/bookings/current/', { interval: 3000, live: ['booking'] });
  const [history, setHistory] = useState([]);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState(null);
  const booking = data?.booking;

  useEffect(() => {
    api('/bookings/').then(setHistory).catch(() => {});
  }, [booking?.status]);

  const cancel = async () => {
    // eslint-disable-next-line no-alert
    if (!window.confirm(`Cancel your booking for seat ${booking.seat_id}? The seat goes back to other students.`)) return;
    setBusy(true);
    try {
      await api(`/bookings/${booking.id}/cancel/`, { method: 'POST' });
      setMessage('Booking cancelled. The seat is free for others.');
      reload();
    } catch (err) {
      setMessage(err.message);
    } finally {
      setBusy(false);
    }
  };

  if (loading && !data) return <p className="page-loading">Loading your pass…</p>;
  if (error && !data) return <p className="form-error" role="alert">{error.message}</p>;

  return (
    <div className="pass-page">
      {message && <p className="form-ok" role="status">{message}</p>}

      {!booking && (
        <section className="pass-empty">
          <h1>No seat booked</h1>
          {data?.last_booking?.end_reason && (
            <p>{`Your last booking, seat ${data.last_booking.seat_id}, ${END_TEXT[data.last_booking.end_reason] || 'has ended'}.`}</p>
          )}
          <Link to="/seats" className="btn-primary">Choose a seat</Link>
        </section>
      )}

      {booking && (
        <section className={`pass pass-${booking.status}`} aria-label="Library pass">
          <div className="pass-head">
            <p className="pass-kind">{booking.status === 'pending' ? 'Entry pass' : 'Exit pass'}</p>
            <h1>{`Seat ${booking.seat_id}`}</h1>
            <p>{booking.zone}</p>
            {booking.amenities.length > 0 && <p className="muted">{booking.amenities.join(', ')}</p>}
          </div>

          {booking.qr ? (
            <figure className="pass-qr">
              <img src={booking.qr.image} alt={`QR code for seat ${booking.seat_id}`} width="240" height="240" />
              <figcaption>
                {booking.status === 'pending'
                  ? 'Show this at the library gate. It works once.'
                  : 'Scan this at the gate when you leave. It frees your seat for the next student.'}
              </figcaption>
            </figure>
          ) : <p className="form-error">Your QR could not be loaded. Refresh the page.</p>}

          {booking.status === 'pending' && (
            <>
              <EntryCountdown booking={booking} serverTime={data.server_time} onExpired={reload} />
              <button type="button" className="btn-quiet" disabled={busy} onClick={cancel}>Cancel booking</button>
            </>
          )}
          {booking.status === 'active' && (
            <p className="checked-in">{`Checked in at ${formatTime(booking.checked_in_at)}.`}</p>
          )}
        </section>
      )}

      {booking?.status === 'active' && <FocusTimer />}
      {booking && (
        <p className="muted pass-report">
          {'Something wrong with your seat? '}
          <Link to="/report">Report it</Link>
          .
        </p>
      )}

      {history.length > 0 && (
        <section className="history">
          <h2>Recent bookings</h2>
          <table>
            <thead>
              <tr>
                <th scope="col">Booked</th>
                <th scope="col">Seat</th>
                <th scope="col">Outcome</th>
              </tr>
            </thead>
            <tbody>
              {history.slice(0, 10).map((b) => (
                <tr key={b.id}>
                  <td>{formatDateTime(b.created_at)}</td>
                  <td>{b.seat_id}</td>
                  <td>{outcome(b)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      )}
    </div>
  );
}

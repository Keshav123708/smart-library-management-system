import { useMemo, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { api } from '../api';
import { useAuth } from '../auth';
import {
  formatClock, formatTime, useCountdown, usePoll,
} from '../hooks';
import SeatGrid, { Legend, STATUS_LABEL } from '../components/SeatGrid';
import StaleBanner from '../components/StaleBanner';
import ForecastPanel from '../components/ForecastPanel';
import RecommendedSeats from '../components/RecommendedSeats';
import { useLive, useLiveEvent } from '../live';

function HoldTimer({ deadline, serverTime }) {
  const left = useCountdown(deadline, serverTime);
  if (left == null) return null;
  return <span>{`hold ends in ${formatClock(left)}`}</span>;
}

export default function SeatsPage() {
  const { user } = useAuth();
  const navigate = useNavigate();
  const isAdmin = user.role === 'admin';
  const { student } = user;
  const {
    data, error, loading, updatedAt, reload, setData,
  } = usePoll('/seat-map/', {
    interval: 3000, cacheKey: 'slms.seatmap', live: ['seat'], liveInterval: 60000,
  });
  const { connected } = useLive();

  // Apply a pushed seat change instantly (the debounced refetch above then
  // refreshes counts, your booking and admin-only fields).
  useLiveEvent(['seat'], ({ seat }) => {
    setData((prev) => {
      if (!prev) return prev;
      const seats = prev.seats.map((s) => (s.seat_id === seat.seat_id
        ? { ...s, ...seat, is_mine: s.is_mine && seat.status !== 'free' && seat.status !== 'released' }
        : s));
      return { ...prev, seats };
    });
  });
  const waitlist = usePoll(student ? '/waitlist/' : null, { interval: 10000, enabled: Boolean(student) });

  const [zoneCode, setZoneCode] = useState(null);
  const [filters, setFilters] = useState([]);
  const [selectedId, setSelectedId] = useState(null);
  const [message, setMessage] = useState(null);
  const [busy, setBusy] = useState(false);

  const zones = data?.zones || [];
  const zone = zones.find((z) => z.code === zoneCode) || zones[0];
  const seats = useMemo(() => data?.seats || [], [data]);
  const amenityLabel = useMemo(
    () => Object.fromEntries((data?.amenities || []).map((a) => [a.code, a.label])),
    [data],
  );

  const zoneCounts = useMemo(() => {
    const counts = {};
    seats.forEach((s) => {
      counts[s.zone] = counts[s.zone] || { free: 0, total: 0 };
      counts[s.zone].total += 1;
      if (s.bookable) counts[s.zone].free += 1;
    });
    return counts;
  }, [seats]);

  const zoneSeats = seats.filter((s) => s.zone === zone?.code);
  const matches = filters.length ? (s) => filters.every((f) => s.amenities.includes(f)) : null;
  const matchingFree = zoneSeats.filter((s) => s.bookable && (!matches || matches(s))).length;
  const selected = seats.find((s) => s.seat_id === selectedId);
  const myBooking = data?.my_booking;
  const myWait = waitlist.data?.find((w) => w.status === 'waiting' && (w.zone === zone?.code || !w.zone));
  const offer = waitlist.data?.find((w) => w.status === 'notified');

  const toggleFilter = (code) => setFilters((f) => (f.includes(code) ? f.filter((x) => x !== code) : [...f, code]));

  const run = async (fn, success) => {
    setBusy(true);
    setMessage(null);
    try {
      const result = await fn();
      if (success) setMessage({ kind: 'ok', text: success });
      await reload();
      return result;
    } catch (err) {
      setMessage({ kind: 'error', text: err.message });
      await reload();
      return null;
    } finally {
      setBusy(false);
    }
  };

  const book = async () => {
    const booking = await run(() => api('/bookings/', { method: 'POST', body: { seat_id: selected.seat_id } }));
    if (booking) navigate('/pass');
  };
  const joinWaitlist = () => run(
    () => api('/waitlist/', { method: 'POST', body: { zone: zone.code } }),
    `You're on the waitlist for ${zone.name}. We'll notify you the moment a seat frees up.`,
  ).then(() => waitlist.reload());
  const leaveWaitlist = () => run(() => api(`/waitlist/${myWait.id}/`, { method: 'DELETE' }), 'You left the waitlist.')
    .then(() => waitlist.reload());
  const adminRelease = () => run(
    () => api(`/admin/seats/${selected.seat_id}/release/`, { method: 'POST' }),
    `Seat ${selected.seat_id} released.`,
  );
  const adminToggle = () => run(
    () => api(`/admin/seats/${selected.seat_id}/`, { method: 'PATCH', body: { is_active: selected.status === 'unavailable' } }),
    selected.status === 'unavailable' ? `Seat ${selected.seat_id} is back in service.` : `Seat ${selected.seat_id} taken out of service.`,
  );

  if (loading && !data) return <p className="page-loading">Loading the seat map…</p>;
  if (!data) return <p className="form-error" role="alert">{error?.message}</p>;

  return (
    <div className="seats-page">
      <StaleBanner error={error} updatedAt={updatedAt} />

      {student && (
        <section className="profile-strip" aria-label="Your profile">
          <div>
            <h1>{student.name}</h1>
            <p>
              {`${student.branch}, year ${student.year}, semester ${student.semester}`}
              <span className="muted">{` (roll no. ${student.roll_no})`}</span>
            </p>
          </div>
          {myBooking && (
            <Link to="/pass" className={`hold-pill hold-${myBooking.status}`}>
              {myBooking.status === 'pending' ? `Seat ${myBooking.seat_id} held. Show your pass at the gate` : `Checked in at ${myBooking.seat_id}. View exit pass`}
            </Link>
          )}
        </section>
      )}
      {isAdmin && <h1 className="page-title">Library floor</h1>}

      {offer && !myBooking && (
        <div className="callout callout-ok" role="status">
          {`Seat ${offer.offered_seat} just opened up for you. Book it before someone else does.`}
          <button type="button" className="btn-primary btn-small" onClick={() => { setZoneCode(offer.offered_zone); setSelectedId(offer.offered_seat); }}>
            Show seat
          </button>
        </div>
      )}
      {!data.library_open && <div className="callout callout-warn">The library is closed. Bookings open again at opening time.</div>}

      {student && !myBooking && data.library_open && (
        <RecommendedSeats
          amenities={filters}
          onPick={(r) => { setZoneCode(r.zone); setSelectedId(r.seat_id); setMessage(null); }}
        />
      )}

      <div className="zone-tabs" role="tablist" aria-label="Zones">
        {zones.map((z) => {
          const c = zoneCounts[z.code] || { free: 0, total: 0 };
          return (
            <button
              key={z.code}
              type="button"
              role="tab"
              aria-selected={z.code === zone?.code}
              className="zone-tab"
              onClick={() => { setZoneCode(z.code); setSelectedId(null); }}
            >
              <strong>{z.name}</strong>
              <span>
                <b className={c.free ? 'count-free' : 'count-full'}>{c.free}</b>
                {` free of ${c.total}`}
              </span>
            </button>
          );
        })}
      </div>

      <div className="floor">
        <div className="floor-main">
          <div className="floor-toolbar">
            <fieldset className="filters">
              <legend>Only show seats with</legend>
              {(data.amenities || []).map((a) => (
                <label key={a.code} className={`chip ${filters.includes(a.code) ? 'chip-on' : ''}`}>
                  <input type="checkbox" checked={filters.includes(a.code)} onChange={() => toggleFilter(a.code)} />
                  {a.label}
                </label>
              ))}
            </fieldset>
          </div>
          {zone && (
            <>
              <p className="zone-desc">
                {zone.description}
                {filters.length > 0 && <strong>{` ${matchingFree} free seat${matchingFree === 1 ? '' : 's'} match your filters.`}</strong>}
              </p>
              <SeatGrid
                zone={zone}
                seats={zoneSeats}
                selectedId={selectedId}
                onSelect={setSelectedId}
                matches={matches}
              />
            </>
          )}
          <Legend />
          <p className="updated muted">
            <i className={`live-dot ${connected ? 'live-on' : ''}`} aria-hidden="true" />
            {connected
              ? 'Live: seats change here the moment someone books, scans in or leaves.'
              : `Updated ${updatedAt ? formatTime(updatedAt.toISOString()) : ''}, refreshing every 3 seconds.`}
          </p>
          {zone && <ForecastPanel zoneCode={zone.code} />}
        </div>

        <aside className={`seat-panel ${selected ? 'seat-panel-open' : ''}`} aria-live="polite">
          {message && <p className={message.kind === 'ok' ? 'form-ok' : 'form-error'} role="alert">{message.text}</p>}
          {!selected && (
            <div className="seat-panel-empty">
              <h2>Pick a seat</h2>
              <p>
                Tap any free desk on the plan. Booking holds it for 10 minutes while you walk
                over and scan your pass at the gate.
              </p>
              {student && !myBooking && zone && zoneCounts[zone.code]?.free === 0 && !myWait && (
                <button type="button" className="btn-secondary" disabled={busy} onClick={joinWaitlist}>
                  {`Join the waitlist for ${zone.name}`}
                </button>
              )}
              {myWait && (
                <div className="wait-box">
                  <p>{`You're number ${myWait.position} on the waitlist for ${myWait.zone_name}.`}</p>
                  <button type="button" className="btn-quiet" disabled={busy} onClick={leaveWaitlist}>Leave waitlist</button>
                </div>
              )}
            </div>
          )}
          {selected && (
            <div className="seat-detail">
              <h2>{`Seat ${selected.seat_id}`}</h2>
              <p className={`status-line status-${selected.status}`}>
                {STATUS_LABEL[selected.status]}
                {selected.status === 'pending' && selected.hold_expires_at && (
                  <>
                    {', '}
                    <HoldTimer deadline={selected.hold_expires_at} serverTime={data.server_time} />
                  </>
                )}
              </p>
              <p className="muted">{zone?.name}</p>
              {selected.amenities.length > 0 && (
                <ul className="tag-list">
                  {selected.amenities.map((a) => <li key={a}>{amenityLabel[a] || a}</li>)}
                </ul>
              )}

              {student && selected.bookable && !myBooking && (
                <button type="button" className="btn-primary btn-block" disabled={busy || !data.library_open} onClick={book}>
                  {busy ? 'Booking…' : `Book seat ${selected.seat_id}`}
                </button>
              )}
              {student && selected.bookable && myBooking && (
                <p className="muted">{`You already hold seat ${myBooking.seat_id}. Cancel it from your pass to switch.`}</p>
              )}
              {student && selected.is_mine && <Link to="/pass" className="btn-secondary btn-block">Show my pass</Link>}

              {isAdmin && (
                <div className="admin-actions">
                  {selected.booked_by && <p>{`Booked by roll no. ${selected.booked_by}`}</p>}
                  {(selected.status === 'pending' || selected.status === 'active') && (
                    <button type="button" className="btn-secondary" disabled={busy} onClick={adminRelease}>Release seat</button>
                  )}
                  <button type="button" className="btn-quiet" disabled={busy} onClick={adminToggle}>
                    {selected.status === 'unavailable' ? 'Put back in service' : 'Take out of service'}
                  </button>
                </div>
              )}
              <button type="button" className="btn-quiet close-detail" onClick={() => setSelectedId(null)}>Close</button>
            </div>
          )}
        </aside>
      </div>
    </div>
  );
}

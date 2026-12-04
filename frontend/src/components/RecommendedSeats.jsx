import { useEffect, useRef, useState } from 'react';
import { api } from '../api';
import { useLiveEvent } from '../live';

// "Best seats for you": ranked by the backend recommender (amenities you
// filtered for, your usual zones, a quiet neighbourhood and the crowd forecast).
export default function RecommendedSeats({ amenities, onPick }) {
  const [data, setData] = useState(null);
  const [tick, setTick] = useState(0);
  const key = amenities.join(',');
  const timer = useRef(null);

  useEffect(() => {
    let alive = true;
    api(`/smart/recommend-seats/?amenities=${encodeURIComponent(key)}`)
      .then((d) => { if (alive) setData(d); })
      .catch(() => {});
    return () => { alive = false; };
  }, [key, tick]);

  // A seat you were offered may get taken: refresh (at most every 5 s) on seat changes.
  useLiveEvent(['seat'], () => {
    window.clearTimeout(timer.current);
    timer.current = window.setTimeout(() => setTick((t) => t + 1), 5000);
  });
  useEffect(() => () => window.clearTimeout(timer.current), []);

  const recs = data?.recommendations || [];
  if (!data) return null;
  return (
    <section className="recs" aria-label="Recommended seats">
      <div className="recs-head">
        <h2>Best seats for you right now</h2>
        <p className="muted">
          {amenities.length
            ? 'Matched to your filters, your usual zones and how busy each zone will be.'
            : 'Based on your usual zones, quiet neighbours and the crowd forecast.'}
        </p>
      </div>
      {recs.length === 0 ? (
        <p className="muted">No free seat matches right now. Try fewer filters or join a waitlist.</p>
      ) : (
        <ol className="recs-list">
          {recs.map((r) => (
            <li key={r.seat_id}>
              <button type="button" className="rec" onClick={() => onPick(r)}>
                <span className="rec-seat">{r.seat_id}</span>
                <span className="rec-body">
                  <strong>{r.zone_name}</strong>
                  <span>{r.reasons.join(' · ') || 'Free now'}</span>
                </span>
              </button>
            </li>
          ))}
        </ol>
      )}
    </section>
  );
}

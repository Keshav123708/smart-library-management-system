import { useState } from 'react';

export function hourLabel(h) {
  const suffix = h < 12 ? 'am' : 'pm';
  const twelve = h % 12 === 0 ? 12 : h % 12;
  return `${twelve}${suffix}`;
}

/**
 * Hour-by-hour utilisation for one zone: forecast bars with the 80% band as a
 * whisker, actual utilisation as a dot for hours that are over.
 */
export default function ForecastChart({ zone, currentHour, compact = false }) {
  const [focus, setFocus] = useState(null);
  const { hours } = zone;
  const describe = (p) => {
    const base = `${hourLabel(p.hour)}: forecast ${Math.round(p.predicted_pct)}% full (likely ${Math.round(p.low_pct)}–${Math.round(p.high_pct)}%)`;
    return p.actual_pct != null ? `${base}, actual ${Math.round(p.actual_pct)}%` : base;
  };
  return (
    <figure className={`fc ${compact ? 'fc-compact' : ''}`}>
      <div className="fc-plot" role="group" aria-label={`${zone.name} forecast by hour`}>
        <span className="fc-grid fc-grid-50" aria-hidden="true" />
        <span className="fc-grid fc-grid-100" aria-hidden="true" />
        {hours.map((p) => {
          const text = describe(p);
          const isNow = p.hour === currentHour;
          return (
            <button
              type="button"
              key={p.hour}
              className={`fc-col ${p.actual_pct != null ? 'fc-past' : ''} ${isNow ? 'fc-now' : ''}`}
              aria-label={text}
              onMouseEnter={() => setFocus(text)}
              onFocus={() => setFocus(text)}
              onMouseLeave={() => setFocus(null)}
              onBlur={() => setFocus(null)}
            >
              <span className="fc-bar" style={{ height: `${Math.max(1, p.predicted_pct)}%` }} />
              <span className="fc-band" style={{ bottom: `${p.low_pct}%`, height: `${Math.max(0.5, p.high_pct - p.low_pct)}%` }} />
              {p.actual_pct != null && <span className="fc-dot" style={{ bottom: `${p.actual_pct}%` }} />}
            </button>
          );
        })}
      </div>
      <div className="fc-axis" aria-hidden="true">
        {hours.map((p) => <span key={p.hour}>{p.hour % 3 === 1 ? hourLabel(p.hour) : ''}</span>)}
      </div>
      {!compact && (
        <ul className="legend legend-compact fc-legend">
          <li>
            <i className="swatch fc-key-bar" aria-hidden="true" />
            Forecast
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
      )}
      <figcaption className="readout" aria-live="polite">{focus || (compact ? '' : 'Hover an hour for details.')}</figcaption>
    </figure>
  );
}

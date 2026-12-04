import { useState } from 'react';
import { usePoll } from '../hooks';
import ForecastChart, { hourLabel } from './ForecastChart';

function localIso(date) {
  const offset = date.getTimezoneOffset() * 60000;
  return new Date(date.getTime() - offset).toISOString().slice(0, 10);
}

// Student-facing "how busy will it be" panel for the zone on screen.
export default function ForecastPanel({ zoneCode }) {
  const [dayOffset, setDayOffset] = useState(0);
  const day = new Date();
  day.setDate(day.getDate() + dayOffset);
  const { data, error } = usePoll(`/forecast/?date=${localIso(day)}`, { interval: 300000 });
  const zone = data?.zones?.find((z) => z.code === zoneCode);

  if (error && !data) return null;
  if (!zone) return <section className="forecast-panel"><p className="muted">Loading the forecast…</p></section>;

  const quiet = zone.quietest_upcoming;
  let headline;
  if (dayOffset === 0 && quiet) {
    headline = `Quietest time left today: ${hourLabel(quiet.hour)}, about ${Math.round(quiet.predicted_pct)}% full.`;
  } else if (dayOffset === 0) {
    headline = 'The library is closing for today.';
  } else {
    headline = `Busiest tomorrow around ${hourLabel(zone.busiest.hour)} (about ${Math.round(zone.busiest.predicted_pct)}% full).`;
  }

  return (
    <section className="forecast-panel" aria-labelledby="forecast-title">
      <div className="forecast-head">
        <h2 id="forecast-title">{`How busy ${zone.name} gets`}</h2>
        <div className="seg" role="group" aria-label="Day">
          <button type="button" aria-pressed={dayOffset === 0} onClick={() => setDayOffset(0)}>Today</button>
          <button type="button" aria-pressed={dayOffset === 1} onClick={() => setDayOffset(1)}>Tomorrow</button>
        </div>
      </div>
      <p className="forecast-headline">{headline}</p>
      <ForecastChart zone={zone} currentHour={data.current_hour} />
      <p className="hint">
        {zone.method === 'model'
          ? `Predicted from past bookings${data.is_exam_day ? ' (exam period, so expect more students)' : ''}. Typical error about ${Math.round(data.model?.mae_pct ?? 0)} points.`
          : 'Based on the average of recent weeks until enough history exists for the model.'}
      </p>
    </section>
  );
}

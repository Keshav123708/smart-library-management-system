// Zone floor plan: seats laid out by row/column with a centre aisle,
// colour-coded by status (report Section 4.3).
export const STATUS_LABEL = {
  free: 'Free',
  pending: 'Held for gate scan',
  active: 'Occupied',
  released: 'Just freed',
  unavailable: 'Out of service',
};

export default function SeatGrid({
  zone, seats, selectedId, onSelect, matches,
}) {
  const rows = zone.rows || Math.max(0, ...seats.map((s) => s.row));
  const cols = zone.cols || Math.max(0, ...seats.map((s) => s.col));
  const aisleAfter = cols >= 6 ? Math.floor(cols / 2) : null;
  const byPos = new Map(seats.map((s) => [`${s.row}-${s.col}`, s]));

  const template = [];
  for (let c = 1; c <= cols; c += 1) {
    template.push('minmax(0, 1fr)');
    if (c === aisleAfter) template.push('var(--aisle)');
  }

  return (
    <div className="room" role="group" aria-label={`${zone.name} floor plan`}>
      <div className="room-wall" aria-hidden="true">
        <span>{zone.floor}</span>
      </div>
      <div className="room-grid" style={{ gridTemplateColumns: template.join(' ') }}>
        {Array.from({ length: rows }, (_, r) => r + 1).flatMap((row) => {
          const cells = [];
          for (let col = 1; col <= cols; col += 1) {
            const seat = byPos.get(`${row}-${col}`);
            if (!seat) {
              cells.push(<span key={`${row}-${col}`} className="seat-gap" />);
            } else {
              const dim = matches && !matches(seat);
              const label = `Seat ${seat.seat_id}, ${STATUS_LABEL[seat.status]}${seat.is_mine ? ', your booking' : ''}`;
              cells.push(
                <button
                  type="button"
                  key={seat.seat_id}
                  className={[
                    'seat', `seat-${seat.status}`,
                    seat.is_mine ? 'seat-mine' : '',
                    selectedId === seat.seat_id ? 'seat-selected' : '',
                    dim ? 'seat-dim' : '',
                  ].join(' ')}
                  aria-label={label}
                  aria-pressed={selectedId === seat.seat_id}
                  title={label}
                  onClick={() => onSelect(seat.seat_id)}
                >
                  {seat.seat_id.replace(zone.code, '')}
                </button>,
              );
            }
            if (col === aisleAfter) cells.push(<span key={`aisle-${row}`} className="seat-aisle" aria-hidden="true" />);
          }
          return cells;
        })}
      </div>
      <div className="room-door" aria-hidden="true"><span>Entrance from the gate</span></div>
    </div>
  );
}

export function Legend() {
  return (
    <ul className="legend" aria-label="Seat colours">
      {['free', 'released', 'pending', 'active', 'unavailable'].map((s) => (
        <li key={s}>
          <i className={`swatch seat-${s}`} aria-hidden="true" />
          {STATUS_LABEL[s]}
        </li>
      ))}
    </ul>
  );
}

import { formatTime } from '../hooks';

// Shown when polling fails: the last good data stays on screen (Table 4 mitigation).
export default function StaleBanner({ error, updatedAt }) {
  if (!error || error.status === 401) return null;
  return (
    <div className="callout callout-warn" role="status">
      {updatedAt
        ? `Connection lost. Showing the seat map from ${formatTime(updatedAt.toISOString())} and retrying.`
        : `${error.message} Retrying.`}
    </div>
  );
}

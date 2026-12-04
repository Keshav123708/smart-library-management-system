import { useCallback, useState } from 'react';
import { Link } from 'react-router-dom';
import { useLiveEvent } from '../live';

// Shows live notifications (waitlist offers, expiry reminders) as toasts.
export default function Toaster() {
  const [toasts, setToasts] = useState([]);

  const dismiss = useCallback((id) => setToasts((list) => list.filter((t) => t.id !== id)), []);

  useLiveEvent(['notification'], (message) => {
    setToasts((list) => [...list.slice(-2), message]);
    window.setTimeout(() => dismiss(message.id), 9000);
  });

  if (!toasts.length) return null;
  return (
    <div className="toasts" role="status" aria-live="polite">
      {toasts.map((t) => (
        <div key={t.id} className={`toast toast-${t.kind}`}>
          <strong>{t.title}</strong>
          {t.body && <span>{t.body}</span>}
          <div className="toast-actions">
            {t.url && t.url !== '/' && <Link to={t.url} onClick={() => dismiss(t.id)}>Open</Link>}
            <button type="button" className="btn-quiet btn-small" onClick={() => dismiss(t.id)}>Dismiss</button>
          </div>
        </div>
      ))}
    </div>
  );
}

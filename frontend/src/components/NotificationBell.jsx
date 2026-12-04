import { useEffect, useRef, useState } from 'react';
import { api } from '../api';
import { formatDateTime, usePoll } from '../hooks';

export default function NotificationBell() {
  const { data, reload } = usePoll('/notifications/', { interval: 10000, live: ['notification'] });
  const [open, setOpen] = useState(false);
  const panelRef = useRef(null);
  const unread = data?.unread || 0;

  useEffect(() => {
    if (!open) return undefined;
    const onKey = (e) => { if (e.key === 'Escape') setOpen(false); };
    const onClick = (e) => { if (panelRef.current && !panelRef.current.contains(e.target)) setOpen(false); };
    document.addEventListener('keydown', onKey);
    document.addEventListener('mousedown', onClick);
    return () => {
      document.removeEventListener('keydown', onKey);
      document.removeEventListener('mousedown', onClick);
    };
  }, [open]);

  const toggle = async () => {
    const next = !open;
    setOpen(next);
    if (next && unread) {
      await api('/notifications/read-all/', { method: 'POST' }).catch(() => {});
      reload();
    }
  };

  return (
    <div className="bell" ref={panelRef}>
      <button
        type="button"
        className="bell-button"
        aria-expanded={open}
        aria-label={unread ? `Notifications, ${unread} unread` : 'Notifications'}
        onClick={toggle}
      >
        <svg viewBox="0 0 24 24" width="20" height="20" aria-hidden="true">
          <path d="M12 3a6 6 0 0 0-6 6v3.6L4.3 15.4a1 1 0 0 0 .9 1.6h13.6a1 1 0 0 0 .9-1.6L18 12.6V9a6 6 0 0 0-6-6Zm-2.2 15.5a2.3 2.3 0 0 0 4.4 0Z" fill="currentColor" />
        </svg>
        {unread > 0 && <span className="bell-count">{unread}</span>}
      </button>
      {open && (
        <div className="bell-panel" role="dialog" aria-label="Notifications">
          {!data?.items?.length && <p className="muted">Nothing yet. Seat releases and expiries show up here.</p>}
          <ul>
            {data?.items?.map((n) => (
              <li key={n.id} className={`note note-${n.kind}`}>
                <strong>{n.title}</strong>
                {n.body && <span>{n.body}</span>}
                <time dateTime={n.created_at}>{formatDateTime(n.created_at)}</time>
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}

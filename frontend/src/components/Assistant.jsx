import {
  useCallback, useEffect, useRef, useState,
} from 'react';
import { useNavigate } from 'react-router-dom';
import { api } from '../api';
import { useAuth } from '../auth';
import Markdown from './Markdown';

// "Nalanda", the library assistant. Answers come from the backend, which
// uses an AI model with live library data (or rule-based answers when the AI
// is unavailable). Booking/cancel/waitlist are offered as buttons the user
// must tap; they call the normal booking API.

function ActionButton({ action, onDone }) {
  const navigate = useNavigate();
  const [state, setState] = useState('idle');
  const [error, setError] = useState(null);

  const run = async () => {
    setState('busy');
    setError(null);
    try {
      if (action.type === 'book_seat') {
        await api('/bookings/', { method: 'POST', body: { seat_id: action.seat_id } });
        setState('done');
        onDone(`Booked ${action.seat_id}. Your entry pass is open, scan it at the gate within 10 minutes.`);
        navigate('/pass');
      } else if (action.type === 'cancel_booking') {
        await api(`/bookings/${action.booking_id}/cancel/`, { method: 'POST' });
        setState('done');
        onDone('Booking cancelled. The seat is free for others.');
      } else if (action.type === 'join_waitlist') {
        await api('/waitlist/', { method: 'POST', body: action.zone ? { zone: action.zone } : {} });
        setState('done');
        onDone("You're on the waitlist. I'll alert you when a seat frees up.");
      }
    } catch (err) {
      setState('idle');
      setError(err.message);
    }
  };

  const doneLabel = {
    book_seat: `Booked ${action.seat_id}`, cancel_booking: 'Cancelled', join_waitlist: 'Joined',
  }[action.type];
  return (
    <div className="chat-action">
      <button
        type="button"
        className={action.type === 'cancel_booking' ? 'btn-secondary btn-small' : 'btn-primary btn-small'}
        disabled={state !== 'idle'}
        onClick={run}
      >
        {{ busy: 'Working…', done: doneLabel }[state] || action.label}
      </button>
      {action.detail && state === 'idle' && <span className="chat-action-detail">{action.detail}</span>}
      {error && <span className="chat-action-error" role="alert">{error}</span>}
    </div>
  );
}

function modelName(model) {
  if (!model) return '';
  return model.replace(/:free$/, '').split('/').pop();
}

export default function Assistant() {
  const { user } = useAuth();
  const [open, setOpenState] = useState(() => {
    try { return window.sessionStorage.getItem('slms.chat.open') === '1'; } catch { return false; }
  });
  const setOpen = useCallback((value) => {
    setOpenState(value);
    try { window.sessionStorage.setItem('slms.chat.open', value ? '1' : '0'); } catch { /* ignore */ }
  }, []);
  const [messages, setMessages] = useState([]);
  const [suggestions, setSuggestions] = useState([]);
  const [aiEnabled, setAiEnabled] = useState(null);
  const [input, setInput] = useState('');
  const [sending, setSending] = useState(false);
  const [loaded, setLoaded] = useState(false);
  const listRef = useRef(null);
  const inputRef = useRef(null);
  const launcherRef = useRef(null);

  useEffect(() => {
    if (!open || loaded) return;
    api('/assistant/history/').then((data) => {
      setMessages(data.messages);
      setSuggestions(data.suggestions);
      setAiEnabled(data.ai_enabled);
      setLoaded(true);
    }).catch(() => setLoaded(true));
  }, [open, loaded]);

  useEffect(() => {
    if (open) window.setTimeout(() => inputRef.current?.focus(), 50);
  }, [open]);

  useEffect(() => {
    const el = listRef.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [messages, sending, open]);

  const close = useCallback(() => {
    setOpen(false);
    launcherRef.current?.focus();
  }, [setOpen]);

  useEffect(() => {
    if (!open) return undefined;
    const onKey = (e) => { if (e.key === 'Escape') close(); };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [open, close]);

  const addNote = (text) => setMessages((list) => [...list, {
    id: `note-${Date.now()}`, role: 'note', content: text,
  }]);

  const send = async (text) => {
    const message = (text ?? input).trim();
    if (!message || sending) return;
    setInput('');
    setMessages((list) => [...list, { id: `u-${Date.now()}`, role: 'user', content: message }]);
    setSending(true);
    try {
      const reply = await api('/assistant/chat/', { method: 'POST', body: { message } });
      setMessages((list) => [...list, {
        id: reply.id, role: 'assistant', content: reply.reply, meta: reply,
      }]);
      if (reply.suggestions?.length) setSuggestions(reply.suggestions);
    } catch (err) {
      setMessages((list) => [...list, {
        id: `e-${Date.now()}`, role: 'note', content: err.status === 429 ? 'Too many messages. Wait a moment and try again.' : err.message,
      }]);
    } finally {
      setSending(false);
    }
  };

  const clear = async () => {
    await api('/assistant/history/', { method: 'DELETE' }).catch(() => {});
    setMessages([]);
  };

  if (!user) return null;
  const firstName = user.student?.name?.split(' ')[0] || user.display_name?.split(' ')[0] || '';
  const lastAi = [...messages].reverse().find((m) => m.role === 'assistant')?.meta;
  const offline = lastAi ? lastAi.mode === 'offline' : aiEnabled === false;

  return (
    <>
      <button
        ref={launcherRef}
        type="button"
        className={`chat-launcher ${open ? 'chat-launcher-open' : ''}`}
        aria-expanded={open}
        aria-controls="assistant-panel"
        onClick={() => (open ? close() : setOpen(true))}
      >
        <svg viewBox="0 0 24 24" width="22" height="22" aria-hidden="true">
          <path d="M4 5.5A2.5 2.5 0 0 1 6.5 3h11A2.5 2.5 0 0 1 20 5.5v8a2.5 2.5 0 0 1-2.5 2.5H10l-4.2 3.6c-.5.4-1.3.1-1.3-.6V16A2.5 2.5 0 0 1 4 13.5z" fill="currentColor" />
          <circle cx="9" cy="9.6" r="1.2" fill="var(--green-900)" />
          <circle cx="15" cy="9.6" r="1.2" fill="var(--green-900)" />
        </svg>
        <span>{open ? 'Close' : 'Ask Nalanda'}</span>
      </button>

      {open && (
        <section id="assistant-panel" className="chat-panel" aria-label="Library assistant">
          <header className="chat-head">
            <div>
              <h2>Nalanda</h2>
              <p>
                <i className={`chat-dot ${offline ? 'chat-dot-off' : ''}`} aria-hidden="true" />
                {offline
                  ? 'Offline answers (AI unavailable right now)'
                  : `AI assistant with live library data${lastAi?.model ? ` · ${modelName(lastAi.model)}` : ''}`}
              </p>
            </div>
            <div className="chat-head-actions">
              {messages.length > 0 && (
                <button type="button" className="btn-quiet btn-small on-dark" onClick={clear}>New chat</button>
              )}
              <button type="button" className="chat-x" aria-label="Close assistant" onClick={close}>×</button>
            </div>
          </header>

          <div className="chat-list" ref={listRef} aria-live="polite">
            {messages.length === 0 && loaded && (
              <div className="chat-welcome">
                <p className="chat-hello">{`Hi${firstName ? ` ${firstName}` : ''}, what can I help with?`}</p>
                <p className="muted">
                  {user.role === 'admin'
                    ? 'Ask about occupancy, no-shows, forecasts, alerts or open issue reports.'
                    : 'I can find you a seat, tell you when it’s quiet, look up books, check your pass and show your study stats.'}
                </p>
              </div>
            )}
            {messages.map((m) => (
              <div key={m.id} className={`chat-msg chat-${m.role}`}>
                {m.role === 'assistant' ? <Markdown text={m.content} /> : <p>{m.content}</p>}
                {m.role === 'assistant' && m.meta?.actions?.length > 0 && (
                  <div className="chat-actions">
                    {m.meta.actions.map((a) => (
                      <ActionButton key={`${a.type}-${a.seat_id || a.booking_id || a.zone || ''}`} action={a} onDone={addNote} />
                    ))}
                  </div>
                )}
                {m.role === 'assistant' && m.meta?.tools?.length > 0 && (
                  <p className="chat-tools">{`Checked: ${[...new Set(m.meta.tools)].map((t) => t.replace(/_/g, ' ')).join(', ')}`}</p>
                )}
              </div>
            ))}
            {sending && (
              <div className="chat-msg chat-assistant chat-typing" aria-label="Nalanda is typing">
                <span />
                <span />
                <span />
              </div>
            )}
          </div>

          {suggestions.length > 0 && !sending && (
            <div className="chat-suggest" aria-label="Suggestions">
              {suggestions.map((s) => (
                <button key={s} type="button" className="chip" onClick={() => send(s)}>{s}</button>
              ))}
            </div>
          )}

          <form className="chat-form" onSubmit={(e) => { e.preventDefault(); send(); }}>
            <label htmlFor="chat-input" className="sr-only">Message</label>
            <input
              id="chat-input"
              ref={inputRef}
              value={input}
              maxLength={1000}
              autoComplete="off"
              placeholder="Ask about seats, books, timings…"
              onChange={(e) => setInput(e.target.value)}
            />
            <button type="submit" className="btn-primary" disabled={sending || !input.trim()}>Send</button>
          </form>
        </section>
      )}
    </>
  );
}

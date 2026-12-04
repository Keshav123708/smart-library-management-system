import { useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { api } from '../api';
import { homePathFor, useAuth } from '../auth';
import {
  currentPushSubscription, disablePush, enablePush, onInstallAvailable, promptInstall, pushSupported,
} from '../pwa';

function AlertSettings() {
  const { user, refreshUser } = useAuth();
  const [email, setEmail] = useState(user.email || '');
  const [message, setMessage] = useState(null);
  const [deviceOn, setDeviceOn] = useState(false);
  const [busy, setBusy] = useState(false);
  const [canInstall, setCanInstall] = useState(false);

  useEffect(() => { currentPushSubscription().then((s) => setDeviceOn(Boolean(s))).catch(() => {}); }, []);
  useEffect(() => onInstallAvailable(setCanInstall), []);

  const save = async (patch, text) => {
    setBusy(true);
    setMessage(null);
    try {
      await api('/auth/preferences/', { method: 'PATCH', body: patch });
      await refreshUser();
      if (text) setMessage({ ok: true, text });
    } catch (err) {
      setMessage({ ok: false, text: err.message });
    } finally {
      setBusy(false);
    }
  };

  const toggleDevice = async () => {
    setBusy(true);
    setMessage(null);
    try {
      if (deviceOn) {
        await disablePush();
        setDeviceOn(false);
        setMessage({ ok: true, text: 'Push alerts turned off on this device.' });
      } else {
        await enablePush();
        setDeviceOn(true);
        if (!user.notify_push) await save({ notify_push: true });
        setMessage({ ok: true, text: 'Push alerts are on for this device.' });
      }
    } catch (err) {
      setMessage({ ok: false, text: err.message });
    } finally {
      setBusy(false);
    }
  };

  const sendTest = async () => {
    await api('/push/test/', { method: 'POST' });
    setMessage({ ok: true, text: 'Test alert sent. It shows here, and by push and email if they are on.' });
  };

  return (
    <section className="settings-block">
      <h2>Alerts</h2>
      <p className="lede">
        SLMS tells you when a seat frees up for you on the waitlist, a few minutes before your
        hold expires, and before a session is closed automatically.
      </p>

      <div className="switch-row">
        <div>
          <strong>Email</strong>
          <p className="muted">{user.email ? `Sent to ${user.email}` : 'Add an address below to get emails.'}</p>
        </div>
        <label className="switch">
          <input
            type="checkbox"
            checked={user.notify_email}
            disabled={busy}
            onChange={(e) => save({ notify_email: e.target.checked })}
          />
          <span className="sr-only">Email alerts</span>
        </label>
      </div>
      <form
        className="inline-form"
        onSubmit={(e) => { e.preventDefault(); save({ email }, 'Email address saved.'); }}
      >
        <label htmlFor="alert-email">Email address</label>
        <div className="manual-row">
          <input id="alert-email" type="email" value={email} onChange={(e) => setEmail(e.target.value)} placeholder="you@thapar.edu" />
          <button type="submit" className="btn-secondary" disabled={busy}>Save</button>
        </div>
      </form>

      <div className="switch-row">
        <div>
          <strong>Push on this device</strong>
          <p className="muted">
            {pushSupported()
              ? 'Pop-up alerts even when SLMS is closed. Works best after installing the app.'
              : 'This browser does not support push alerts.'}
          </p>
        </div>
        <button type="button" className={deviceOn ? 'btn-quiet' : 'btn-secondary'} disabled={busy || !pushSupported()} onClick={toggleDevice}>
          {deviceOn ? 'Turn off' : 'Turn on'}
        </button>
      </div>

      <div className="settings-actions">
        <button type="button" className="btn-quiet" onClick={sendTest}>Send a test alert</button>
        {canInstall && <button type="button" className="btn-primary" onClick={promptInstall}>Install SLMS app</button>}
      </div>
      {message && <p className={message.ok ? 'form-ok' : 'form-error'} role="status">{message.text}</p>}
    </section>
  );
}

export default function AccountPage() {
  const { user, refreshUser } = useAuth();
  const navigate = useNavigate();
  const [current, setCurrent] = useState('');
  const [next, setNext] = useState('');
  const [confirm, setConfirm] = useState('');
  const [error, setError] = useState('');
  const [done, setDone] = useState(false);
  const { student } = user;

  const submit = async (e) => {
    e.preventDefault();
    setError('');
    if (next !== confirm) {
      setError('The new passwords do not match.');
      return;
    }
    try {
      await api('/auth/change-password/', { method: 'POST', body: { current_password: current, new_password: next } });
      setDone(true);
      setCurrent('');
      setNext('');
      setConfirm('');
      const wasForced = user.must_change_password;
      await refreshUser();
      if (wasForced) navigate(homePathFor(user), { replace: true });
    } catch (err) {
      setError(err.message);
    }
  };

  return (
    <div className="account-page">
      <h1 className="page-title">Your account</h1>
      {user.must_change_password && (
        <p className="callout callout-warn">Choose a new password before you continue. Your current one was set by the library.</p>
      )}
      {student && (
        <dl className="profile-dl">
          <dt>Roll number</dt>
          <dd>{student.roll_no}</dd>
          <dt>Branch</dt>
          <dd>{student.branch}</dd>
          <dt>Year and semester</dt>
          <dd>{`Year ${student.year}, semester ${student.semester} (admitted ${student.admission_year})`}</dd>
        </dl>
      )}

      {!user.must_change_password && <AlertSettings />}

      <form className="narrow-form settings-block" onSubmit={submit}>
        <h2>Change password</h2>
        <label htmlFor="cur">Current password</label>
        <input id="cur" type="password" autoComplete="current-password" value={current} onChange={(e) => setCurrent(e.target.value)} required />
        <label htmlFor="new">New password</label>
        <input id="new" type="password" autoComplete="new-password" minLength={8} value={next} onChange={(e) => setNext(e.target.value)} required />
        <p className="hint">At least 8 characters. Avoid common passwords.</p>
        <label htmlFor="confirm">Repeat new password</label>
        <input id="confirm" type="password" autoComplete="new-password" value={confirm} onChange={(e) => setConfirm(e.target.value)} required />
        {error && <p className="form-error" role="alert">{error}</p>}
        {done && <p className="form-ok" role="status">Password changed.</p>}
        <button type="submit" className="btn-primary">Change password</button>
      </form>
    </div>
  );
}

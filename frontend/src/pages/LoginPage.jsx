import { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { homePathFor, useAuth } from '../auth';

// Decorative reading-room plan for the sign-in panel (not live data).
const PLAN = [
  'ffaf-ffff', 'fffa-pfaf', 'afff-ffaf', 'ffpf-affa', 'faff-ffff',
].map((row, r) => ({
  id: `r${r}`,
  cells: row.split('').map((kind, c) => ({ id: `r${r}c${c}`, kind })),
}));

export default function LoginPage() {
  const { login } = useAuth();
  const navigate = useNavigate();
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);

  const submit = async (event) => {
    event.preventDefault();
    setError('');
    setBusy(true);
    try {
      const user = await login(username.trim(), password);
      navigate(user.must_change_password ? '/account' : homePathFor(user), { replace: true });
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="login">
      <section className="login-art" aria-hidden="true">
        <div className="login-plan">
          {PLAN.map((row) => (
            <div className="plan-row" key={row.id}>
              {row.cells.map((cell) => (cell.kind === '-'
                ? <span className="plan-aisle" key={cell.id} />
                : <span className={`plan-seat plan-${cell.kind}`} key={cell.id} />))}
            </div>
          ))}
        </div>
        <p className="login-art-caption">Nava Nalanda Central Library, TIET Patiala</p>
      </section>

      <section className="login-form-wrap">
        <form className="login-form" onSubmit={submit} noValidate>
          <h1>Find a seat before you leave your room</h1>
          <p className="lede">
            Sign in with your university roll number. Your branch, year and semester books
            are picked up from it automatically.
          </p>

          <label htmlFor="username">Roll number</label>
          <input
            id="username"
            name="username"
            inputMode="text"
            autoComplete="username"
            placeholder="e.g. 102303520"
            value={username}
            onChange={(e) => setUsername(e.target.value)}
            required
          />
          <p className="hint">Library staff: use your staff ID.</p>

          <label htmlFor="password">Password</label>
          <input
            id="password"
            name="password"
            type="password"
            autoComplete="current-password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            required
          />

          {error && <p className="form-error" role="alert">{error}</p>}

          <button type="submit" className="btn-primary btn-block" disabled={busy || !username || !password}>
            {busy ? 'Signing in…' : 'Sign in'}
          </button>
          <p className="hint">Forgot your password? Ask at the library circulation desk.</p>
        </form>
      </section>
    </div>
  );
}

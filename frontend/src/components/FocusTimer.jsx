import { useEffect, useRef, useState } from 'react';
import { formatClock } from '../hooks';

// Pomodoro focus timer: 25 min focus / 5 min break (long break every 4th).
const MODES = {
  focus: { label: 'Focus', seconds: 25 * 60 },
  short: { label: 'Short break', seconds: 5 * 60 },
  long: { label: 'Long break', seconds: 15 * 60 },
};

function chime() {
  try {
    const ctx = new (window.AudioContext || window.webkitAudioContext)();
    [0, 0.25].forEach((delay, i) => {
      const osc = ctx.createOscillator();
      const gain = ctx.createGain();
      osc.frequency.value = i ? 880 : 660;
      gain.gain.setValueAtTime(0.0001, ctx.currentTime + delay);
      gain.gain.exponentialRampToValueAtTime(0.2, ctx.currentTime + delay + 0.02);
      gain.gain.exponentialRampToValueAtTime(0.0001, ctx.currentTime + delay + 0.5);
      osc.connect(gain).connect(ctx.destination);
      osc.start(ctx.currentTime + delay);
      osc.stop(ctx.currentTime + delay + 0.55);
    });
  } catch { /* audio not available */ }
}

export default function FocusTimer() {
  const [mode, setMode] = useState('focus');
  const [left, setLeft] = useState(MODES.focus.seconds);
  const [running, setRunning] = useState(false);
  const [done, setDone] = useState(0);
  const endAt = useRef(null);
  const title = useRef(document.title);

  useEffect(() => {
    const original = title.current;
    return () => { document.title = original; };
  }, []);

  useEffect(() => {
    if (!running) return undefined;
    endAt.current = Date.now() + left * 1000;
    const id = window.setInterval(() => {
      const remaining = Math.max(0, Math.round((endAt.current - Date.now()) / 1000));
      setLeft(remaining);
      document.title = `${formatClock(remaining)} ${MODES[mode].label} · SLMS`;
      if (remaining === 0) {
        window.clearInterval(id);
        chime();
        setRunning(false);
        if (mode === 'focus') {
          const count = done + 1;
          setDone(count);
          const next = count % 4 === 0 ? 'long' : 'short';
          setMode(next);
          setLeft(MODES[next].seconds);
        } else {
          setMode('focus');
          setLeft(MODES.focus.seconds);
        }
        document.title = title.current;
      }
    }, 500);
    return () => window.clearInterval(id);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [running, mode]);

  const switchTo = (m) => {
    setRunning(false);
    setMode(m);
    setLeft(MODES[m].seconds);
    document.title = title.current;
  };

  const pct = 100 - (left / MODES[mode].seconds) * 100;
  let startLabel = 'Resume';
  if (running) startLabel = 'Pause';
  else if (left === MODES[mode].seconds) startLabel = 'Start';
  return (
    <section className={`focus focus-${mode}`} aria-label="Focus timer">
      <div className="focus-head">
        <h2>Focus timer</h2>
        <p className="muted">{`${done} focus block${done === 1 ? '' : 's'} done this visit`}</p>
      </div>
      <div className="seg" role="group" aria-label="Timer mode">
        {Object.entries(MODES).map(([key, m]) => (
          <button key={key} type="button" aria-pressed={mode === key} onClick={() => switchTo(key)}>{m.label}</button>
        ))}
      </div>
      <p className="focus-time" aria-live="off">{formatClock(left)}</p>
      <div className="countdown-bar" aria-hidden="true"><span style={{ width: `${pct}%` }} /></div>
      <div className="focus-actions">
        <button type="button" className="btn-primary" onClick={() => setRunning((r) => !r)}>
          {startLabel}
        </button>
        <button type="button" className="btn-quiet" onClick={() => switchTo(mode)}>Reset</button>
      </div>
    </section>
  );
}

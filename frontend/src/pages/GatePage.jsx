import {
  useCallback, useEffect, useRef, useState,
} from 'react';
import { api } from '../api';
import { formatTime } from '../hooks';

const READER_ID = 'gate-reader';
function verdictWord(result) {
  if (!result.ok) return 'Not valid';
  return result.event === 'entry' ? 'Let in' : 'Signed out';
}

const DEVICE = typeof navigator !== 'undefined' ? navigator.userAgent.slice(0, 60) : '';

export default function GatePage() {
  const [result, setResult] = useState(null);
  const [log, setLog] = useState([]);
  const [camera, setCamera] = useState('idle'); // idle | starting | on | error
  const [cameraError, setCameraError] = useState('');
  const [manual, setManual] = useState('');
  const [busy, setBusy] = useState(false);
  const scanner = useRef(null);
  const lastToken = useRef({ value: '', at: 0 });
  const busyRef = useRef(false);

  const submit = useCallback(async (token) => {
    const value = token.trim();
    if (!value || busyRef.current) return;
    const now = Date.now();
    if (lastToken.current.value === value && now - lastToken.current.at < 4000) return; // same frame repeat
    lastToken.current = { value, at: now };
    busyRef.current = true;
    setBusy(true);
    try {
      const res = await api('/gate/scan/', { method: 'POST', body: { token: value, device: DEVICE } });
      setResult(res);
      setLog((l) => [res, ...l].slice(0, 12));
    } catch (err) {
      setResult({ ok: false, event: 'unknown', message: err.message });
    } finally {
      busyRef.current = false;
      setBusy(false);
    }
  }, []);

  const stopCamera = useCallback(async () => {
    if (scanner.current) {
      try { await scanner.current.stop(); } catch { /* already stopped */ }
      try { scanner.current.clear(); } catch { /* ignore */ }
      scanner.current = null;
    }
    setCamera('idle');
  }, []);

  const startCamera = async () => {
    setCamera('starting');
    setCameraError('');
    try {
      const { Html5Qrcode } = await import('html5-qrcode');
      scanner.current = new Html5Qrcode(READER_ID, { verbose: false });
      await scanner.current.start(
        { facingMode: 'environment' },
        { fps: 10, qrbox: { width: 240, height: 240 } },
        (text) => submit(text),
        () => {},
      );
      setCamera('on');
    } catch (err) {
      scanner.current = null;
      setCamera('error');
      setCameraError(window.isSecureContext
        ? `Camera could not start: ${err?.message || err}. Allow camera access, or type the code below.`
        : 'Cameras only work over HTTPS (or on localhost). Open this page on the secure URL, or type the code below.');
    }
  };

  useEffect(() => () => { stopCamera(); }, [stopCamera]);

  useEffect(() => {
    if (!result) return undefined;
    const id = window.setTimeout(() => setResult(null), 6000);
    return () => window.clearTimeout(id);
  }, [result]);

  const submitManual = (e) => {
    e.preventDefault();
    lastToken.current = { value: '', at: 0 };
    submit(manual);
    setManual('');
  };

  return (
    <div className="gate-page">
      <h1 className="page-title">Gate scanner</h1>
      <p className="lede">Point the camera at a student&apos;s pass. Entry passes check the student in; exit passes free their seat.</p>

      <div className="gate-layout">
        <section className="gate-camera">
          <div id={READER_ID} className={`reader reader-${camera}`} />
          {camera !== 'on' && (
            <div className="reader-placeholder">
              <button type="button" className="btn-primary" onClick={startCamera} disabled={camera === 'starting'}>
                {camera === 'starting' ? 'Starting camera…' : 'Start camera'}
              </button>
              {cameraError && <p className="form-error">{cameraError}</p>}
            </div>
          )}
          {camera === 'on' && <button type="button" className="btn-quiet" onClick={stopCamera}>Stop camera</button>}

          <form className="manual" onSubmit={submitManual}>
            <label htmlFor="manual-token">Or paste the pass code</label>
            <div className="manual-row">
              <input id="manual-token" value={manual} onChange={(e) => setManual(e.target.value)} autoComplete="off" spellCheck="false" />
              <button type="submit" className="btn-secondary" disabled={busy || !manual.trim()}>Check pass</button>
            </div>
          </form>
        </section>

        <section className="gate-result" aria-live="assertive">
          {!result && <div className="verdict verdict-idle"><p>Waiting for a pass…</p></div>}
          {result && (
            <div className={`verdict ${result.ok ? 'verdict-ok' : 'verdict-no'}`}>
              <p className="verdict-word">
                {verdictWord(result)}
              </p>
              <p className="verdict-msg">{result.message}</p>
              {result.student_name && (
                <p className="verdict-who">
                  <strong>{result.student_name}</strong>
                  {` (${result.roll_no}), seat ${result.seat_id}, ${result.zone}`}
                </p>
              )}
            </div>
          )}

          {log.length > 0 && (
            <>
              <h2>This device</h2>
              <ul className="scan-log">
                {log.map((r) => (
                  <li key={`${r.scanned_at}-${r.booking_id}-${r.message}`} className={r.ok ? 'log-ok' : 'log-no'}>
                    <time>{formatTime(r.scanned_at)}</time>
                    <span>{r.ok ? `${r.event === 'entry' ? 'In' : 'Out'} ${r.seat_id}` : 'Rejected'}</span>
                    <span className="muted">{r.roll_no || r.message}</span>
                  </li>
                ))}
              </ul>
            </>
          )}
        </section>
      </div>
    </div>
  );
}

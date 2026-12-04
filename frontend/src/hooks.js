import {
  useCallback, useEffect, useRef, useState,
} from 'react';
import { api } from './api';
import { useLive, useLiveEvent } from './live';

function readCache(key) {
  if (!key) return null;
  try {
    const raw = window.sessionStorage.getItem(key);
    return raw ? JSON.parse(raw) : null;
  } catch {
    return null;
  }
}

function writeCache(key, value) {
  if (!key) return;
  try { window.sessionStorage.setItem(key, JSON.stringify(value)); } catch { /* ignore */ }
}

const NO_EVENTS = [];

/**
 * Load an API path and keep it fresh. With `live` event types it refetches
 * when those WebSocket events arrive and only polls slowly as a safety net;
 * without a live connection it polls every `interval` ms. Keeps the last good
 * response when the network drops (graceful degradation, risk matrix Table 4)
 * and pauses while the tab is hidden.
 */
export function usePoll(path, {
  interval = 3000, cacheKey = null, enabled = true, live = NO_EVENTS, liveInterval = 30000,
} = {}) {
  const { connected } = useLive();
  const effectiveInterval = connected && live.length ? liveInterval : interval;
  const cached = readCache(cacheKey);
  const [data, setData] = useState(cached?.data ?? null);
  const [error, setError] = useState(null);
  const [updatedAt, setUpdatedAt] = useState(cached?.at ? new Date(cached.at) : null);
  const [loading, setLoading] = useState(!cached);
  const timer = useRef(null);
  const alive = useRef(true);
  const loadedPath = useRef(null);

  const load = useCallback(async () => {
    if (!path) return;
    try {
      const result = await api(path);
      if (!alive.current) return;
      const now = new Date();
      loadedPath.current = path;
      setData(result);
      setError(null);
      setUpdatedAt(now);
      writeCache(cacheKey, { data: result, at: now.toISOString() });
    } catch (err) {
      if (alive.current) setError(err);
    } finally {
      if (alive.current) setLoading(false);
    }
  }, [path, cacheKey]);

  useEffect(() => {
    alive.current = true;
    if (!enabled) return undefined;
    const tick = async () => {
      if (document.visibilityState === 'visible') await load();
      timer.current = window.setTimeout(tick, effectiveInterval);
    };
    // Load right away for a new path; after an interval change, just reschedule.
    timer.current = window.setTimeout(tick, loadedPath.current === path ? effectiveInterval : 0);
    const onVisible = () => { if (document.visibilityState === 'visible') load(); };
    document.addEventListener('visibilitychange', onVisible);
    return () => {
      alive.current = false;
      window.clearTimeout(timer.current);
      document.removeEventListener('visibilitychange', onVisible);
    };
  }, [load, effectiveInterval, enabled, path]);

  const debounce = useRef(null);
  useLiveEvent(live.length ? [...live, 'resync'] : NO_EVENTS, () => {
    window.clearTimeout(debounce.current);
    debounce.current = window.setTimeout(load, 250);
  });
  useEffect(() => () => window.clearTimeout(debounce.current), []);

  return {
    data, error, loading, updatedAt, reload: load, setData,
  };
}

/** Seconds remaining until `deadline`, corrected for client/server clock skew. */
export function useCountdown(deadline, serverTime) {
  const skewRef = useRef(0);
  useEffect(() => {
    if (serverTime) skewRef.current = new Date(serverTime).getTime() - Date.now();
  }, [serverTime]);
  const compute = useCallback(() => {
    if (!deadline) return null;
    const ms = new Date(deadline).getTime() - (Date.now() + skewRef.current);
    return Math.max(0, Math.round(ms / 1000));
  }, [deadline]);
  const [left, setLeft] = useState(compute);
  useEffect(() => {
    setLeft(compute());
    if (!deadline) return undefined;
    const id = window.setInterval(() => setLeft(compute()), 1000);
    return () => window.clearInterval(id);
  }, [deadline, compute]);
  return left;
}

export function formatClock(seconds) {
  if (seconds == null) return '';
  const m = Math.floor(seconds / 60);
  const s = String(seconds % 60).padStart(2, '0');
  return `${m}:${s}`;
}

export function formatTime(iso) {
  if (!iso) return '';
  return new Date(iso).toLocaleTimeString('en-IN', { hour: 'numeric', minute: '2-digit' });
}

export function formatDateTime(iso) {
  if (!iso) return '';
  return new Date(iso).toLocaleString('en-IN', {
    day: 'numeric', month: 'short', hour: 'numeric', minute: '2-digit',
  });
}

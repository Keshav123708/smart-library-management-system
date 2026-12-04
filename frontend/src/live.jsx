import {
  createContext, useContext, useEffect, useMemo, useRef, useState,
} from 'react';
import { getAccessToken, refreshAccess } from './api';
import { useAuth } from './auth';

// One WebSocket per tab to /ws/live/. Authenticates with the JWT as the first
// message, reconnects with backoff, and fans events out to subscribers.
const LiveContext = createContext({ connected: false, subscribe: () => () => {} });

function socketUrl() {
  if (import.meta.env.VITE_WS_URL) return import.meta.env.VITE_WS_URL;
  const scheme = window.location.protocol === 'https:' ? 'wss' : 'ws';
  return `${scheme}://${window.location.host}/ws/live/`;
}

export function LiveProvider({ children }) {
  const { user } = useAuth();
  const [connected, setConnected] = useState(false);
  const listeners = useRef(new Map());

  useEffect(() => {
    if (!user || typeof WebSocket === 'undefined') return undefined;
    let socket = null;
    let stopped = false;
    let attempt = 0;
    let retryTimer = null;
    let pingTimer = null;

    const emit = (message) => {
      [message.type, '*'].forEach((type) => {
        (listeners.current.get(type) || new Set()).forEach((fn) => fn(message));
      });
    };

    const connect = () => {
      if (stopped) return;
      socket = new WebSocket(socketUrl());
      socket.onopen = () => socket.send(JSON.stringify({ type: 'auth', token: getAccessToken() }));
      socket.onmessage = (event) => {
        let message;
        try { message = JSON.parse(event.data); } catch { return; }
        if (message.type === 'ready') {
          attempt = 0;
          setConnected(true);
          emit({ type: 'resync' }); // catch up on anything missed while disconnected
          pingTimer = window.setInterval(() => {
            if (socket.readyState === WebSocket.OPEN) socket.send('{"type":"ping"}');
          }, 25000);
        } else {
          emit(message);
        }
      };
      socket.onclose = async (event) => {
        setConnected(false);
        window.clearInterval(pingTimer);
        if (stopped) return;
        if (event.code === 4401) await refreshAccess(); // expired access token
        attempt += 1;
        const delay = Math.min(30000, 1000 * 2 ** Math.min(attempt, 5)) + Math.random() * 500;
        retryTimer = window.setTimeout(connect, delay);
      };
    };

    connect();
    return () => {
      stopped = true;
      window.clearTimeout(retryTimer);
      window.clearInterval(pingTimer);
      if (socket) socket.close();
      setConnected(false);
    };
  }, [user]);

  const value = useMemo(() => ({
    connected,
    subscribe(type, fn) {
      if (!listeners.current.has(type)) listeners.current.set(type, new Set());
      listeners.current.get(type).add(fn);
      return () => listeners.current.get(type).delete(fn);
    },
  }), [connected]);

  return <LiveContext.Provider value={value}>{children}</LiveContext.Provider>;
}

export function useLive() {
  return useContext(LiveContext);
}

/** Call `handler(message)` for each live event whose type is in `types`. */
export function useLiveEvent(types, handler) {
  const { subscribe } = useLive();
  const saved = useRef(handler);
  useEffect(() => { saved.current = handler; }, [handler]);
  const key = types.join(',');
  useEffect(() => {
    const unsubs = key.split(',').map((type) => subscribe(type, (msg) => saved.current(msg)));
    return () => unsubs.forEach((u) => u());
  }, [key, subscribe]);
}

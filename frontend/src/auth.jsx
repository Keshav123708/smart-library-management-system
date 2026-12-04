import {
  createContext, useCallback, useContext, useEffect, useMemo, useState,
} from 'react';
import {
  api, clearTokens, hasSession, saveTokens, setSessionExpiredHandler,
} from './api';

const AuthContext = createContext(null);

export function homePathFor(user) {
  if (!user) return '/login';
  if (user.role === 'admin') return '/dashboard';
  if (user.role === 'gate') return '/gate';
  return '/seats';
}

export function AuthProvider({ children }) {
  const [user, setUser] = useState(null);
  const [loading, setLoading] = useState(hasSession());

  const logout = useCallback(() => {
    clearTokens();
    setUser(null);
  }, []);

  useEffect(() => {
    setSessionExpiredHandler(() => setUser(null));
    if (!hasSession()) return;
    api('/auth/me/')
      .then(setUser)
      .catch(() => logout())
      .finally(() => setLoading(false));
  }, [logout]);

  const login = useCallback(async (username, password) => {
    const data = await api('/auth/login/', {
      method: 'POST', auth: false, body: { username, password },
    });
    saveTokens(data);
    setUser(data.user);
    return data.user;
  }, []);

  const refreshUser = useCallback(() => api('/auth/me/').then(setUser), []);

  const value = useMemo(() => ({
    user, loading, login, logout, refreshUser,
  }), [user, loading, login, logout, refreshUser]);

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth() {
  return useContext(AuthContext);
}

import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { api, clearToken, getToken, setToken, setUnauthorizedHandler } from "../api/client";
import type { Me, TokenOut } from "../api/types";

interface AuthCtx {
  me: Me | null;
  loading: boolean;
  isAuthenticated: boolean;
  isAdmin: boolean;
  login: (email: string, password: string) => Promise<void>;
  register: (email: string, password: string, name: string, phone: string) => Promise<void>;
  logout: () => void;
  refreshMe: () => Promise<void>;
}

const Ctx = createContext<AuthCtx | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [me, setMe] = useState<Me | null>(null);
  const [loading, setLoading] = useState(true);
  const loadMe = useCallback(async () => {
    if (!getToken()) { setMe(null); setLoading(false); return; }
    try { setMe(await api<Me>("GET", "/auth/me")); }
    catch { clearToken(); setMe(null); }
    finally { setLoading(false); }
  }, []);
  useEffect(() => { setUnauthorizedHandler(() => setMe(null)); void loadMe(); }, [loadMe]);
  const login = useCallback(async (email: string, password: string) => {
    const result = await api<TokenOut>("POST", "/auth/login", { email, password });
    setToken(result.access_token); setMe(await api<Me>("GET", "/auth/me"));
  }, []);
  const register = useCallback(async (email: string, password: string, name: string, phone: string) => {
    const result = await api<TokenOut>("POST", "/auth/register", { email, password, name, phone });
    setToken(result.access_token); setMe(await api<Me>("GET", "/auth/me"));
  }, []);
  const logout = useCallback(() => { clearToken(); setMe(null); }, []);
  const value = useMemo(() => ({ me, loading, isAuthenticated: !!me, isAdmin: !!me?.is_admin, login, register, logout, refreshMe: loadMe }), [me, loading, login, register, logout, loadMe]);
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

export function useAuth() { const value = useContext(Ctx); if (!value) throw new Error("useAuth must be used within AuthProvider"); return value; }

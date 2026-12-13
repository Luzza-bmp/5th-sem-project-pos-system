import React, { createContext, useCallback, useContext, useEffect, useState } from "react";
import {
  apiFetch,
  AuthResponse,
  getStoredRefreshToken,
  getStoredToken,
  setStoredRefreshToken,
  setStoredToken,
  StoreSummary,
  User,
} from "../api/client";

interface AuthContextValue {
  user: User | null;
  stores: StoreSummary[];
  activeStore: StoreSummary | null;
  loading: boolean;
  isLocked: boolean;
  isOnline: boolean;
  setActiveStoreId: (storeId: string) => void;
  applyAuth: (auth: AuthResponse) => void;
  refreshSession: () => Promise<void>;
  lockApp: () => void;
  unlockApp: (pin: string) => Promise<void>;
  logout: () => void;
}

const AuthContext = createContext<AuthContextValue | null>(null);
const ACTIVE_STORE_KEY = "pasaley_active_store_id";

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [user, setUser] = useState<User | null>(null);
  const [stores, setStores] = useState<StoreSummary[]>([]);
  const [activeStoreId, setActiveStoreIdState] = useState<string | null>(
    () => localStorage.getItem(ACTIVE_STORE_KEY)
  );
  const [loading, setLoading] = useState(true);
  const [isLocked, setIsLocked] = useState(false);
  const [isOnline, setIsOnline] = useState(() => navigator.onLine);

  const setActiveStoreId = useCallback((storeId: string) => {
    setActiveStoreIdState(storeId);
    localStorage.setItem(ACTIVE_STORE_KEY, storeId);
  }, []);

  const applyAuth = useCallback((auth: AuthResponse) => {
    setStoredToken(auth.access_token);
    if (auth.refresh_token) {
      setStoredRefreshToken(auth.refresh_token);
    }
    setUser(auth.user);
    setStores(auth.stores);
    setActiveStoreIdState((prev) => {
      if (auth.stores.length > 0 && !auth.stores.some((s) => s.store_id === prev)) {
        const nextId = auth.stores[0].store_id;
        localStorage.setItem(ACTIVE_STORE_KEY, nextId);
        return nextId;
      }
      return prev;
    });
  }, []);

  const refreshSession = useCallback(async () => {
    const token = getStoredToken();
    const refreshToken = getStoredRefreshToken();
    if (!token && !refreshToken) {
      setUser(null);
      setStores([]);
      setLoading(false);
      return;
    }
    try {
      const auth = token
        ? await apiFetch<AuthResponse>("/auth/me")
        : await apiFetch<AuthResponse>("/auth/refresh", {
            method: "POST",
            body: JSON.stringify({ refresh_token: refreshToken }),
          });
      applyAuth(auth);
    } catch {
      setStoredToken(null);
      setStoredRefreshToken(null);
      setUser(null);
      setStores([]);
    } finally {
      setLoading(false);
    }
  }, [applyAuth]);

  const logout = () => {
    const refreshToken = getStoredRefreshToken();
    if (refreshToken) {
      void apiFetch("/auth/logout", {
        method: "POST",
        body: JSON.stringify({ refresh_token: refreshToken }),
      }).catch(() => {});
    }
    setStoredToken(null);
    setStoredRefreshToken(null);
    localStorage.removeItem(ACTIVE_STORE_KEY);
    setUser(null);
    setStores([]);
    setActiveStoreIdState(null);
    setIsLocked(false);
  };

  const lockApp = () => {
    if (user?.app_lock_enabled) {
      setIsLocked(true);
    }
  };

  const unlockApp = async (pin: string) => {
    await apiFetch("/auth/pin/verify", {
      method: "POST",
      body: JSON.stringify({ pin }),
    });
    setIsLocked(false);
  };

  useEffect(() => {
    void refreshSession();
    const onOnline = () => setIsOnline(true);
    const onOffline = () => setIsOnline(false);
    window.addEventListener("online", onOnline);
    window.addEventListener("offline", onOffline);
    return () => {
      window.removeEventListener("online", onOnline);
      window.removeEventListener("offline", onOffline);
    };
  }, [refreshSession]);

  const activeStore = stores.find((s) => s.store_id === activeStoreId) ?? stores[0] ?? null;

  useEffect(() => {
    if (activeStore?.theme_color) {
      document.documentElement.style.setProperty("--primary", activeStore.theme_color);
      document.documentElement.style.setProperty("--primary-hover", activeStore.theme_color);
    }
  }, [activeStore?.theme_color]);

  return (
    <AuthContext.Provider
      value={{
        user,
        stores,
        activeStore,
        loading,
        isLocked,
        isOnline,
        setActiveStoreId,
        applyAuth,
        refreshSession,
        lockApp,
        unlockApp,
        logout,
      }}
    >
      {children}
    </AuthContext.Provider>
  );
}

// eslint-disable-next-line react-refresh/only-export-components
export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used inside AuthProvider");
  return ctx;
}

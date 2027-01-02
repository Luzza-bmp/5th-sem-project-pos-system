import { useQueryClient } from "@tanstack/react-query";
import React, { createContext, useCallback, useContext, useEffect, useState } from "react";
import {
  apiFetch,
  AuthResponse,
  getStoredToken,
  refreshAuthSession,
  setStoredToken,
  StoreSummary,
  User,
} from "../api/client";
import { applyThemeColor, getStoredGuestThemeColor } from "../utils/theme";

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
  logout: () => Promise<void>;
}

const AuthContext = createContext<AuthContextValue | null>(null);
const ACTIVE_STORE_KEY = "pasaley_active_store_id";
const HAS_SESSION_KEY = "pasaley_has_session";

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const queryClient = useQueryClient();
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
    localStorage.setItem(HAS_SESSION_KEY, "1");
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
    localStorage.removeItem("pasaley_token");
    localStorage.removeItem("pasaley_refresh_token");
    const token = getStoredToken();
    const hasSession = localStorage.getItem(HAS_SESSION_KEY) === "1";
    if (!token && !hasSession) {
      setLoading(false);
      return;
    }
    try {
      const auth = token
        ? await apiFetch<AuthResponse>("/auth/me")
        : await refreshAuthSession();
      applyAuth(auth);
    } catch {
      setStoredToken(null);
      localStorage.removeItem(HAS_SESSION_KEY);
      setUser(null);
      setStores([]);
    } finally {
      setLoading(false);
    }
  }, [applyAuth]);

  const logout = useCallback(async () => {
    try {
      await apiFetch("/auth/logout", { method: "POST", keepalive: true });
    } catch {
      // Clear local session even if server is unreachable
    } finally {
      setStoredToken(null);
      localStorage.removeItem(HAS_SESSION_KEY);
      localStorage.removeItem(ACTIVE_STORE_KEY);
      setUser(null);
      setStores([]);
      setActiveStoreIdState(null);
      setIsLocked(false);
      queryClient.clear();
    }
  }, [queryClient]);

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
      applyThemeColor(activeStore.theme_color);
    } else {
      applyThemeColor(getStoredGuestThemeColor());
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

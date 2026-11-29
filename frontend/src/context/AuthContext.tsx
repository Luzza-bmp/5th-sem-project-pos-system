import React, { createContext, useContext, useEffect, useState } from "react";
import { apiFetch, AuthResponse, getStoredToken, setStoredToken, StoreSummary, User } from "../api/client";

interface AuthContextValue {
  user: User | null;
  stores: StoreSummary[];
  activeStore: StoreSummary | null;
  loading: boolean;
  setActiveStoreId: (storeId: string) => void;
  applyAuth: (auth: AuthResponse) => void;
  refreshSession: () => Promise<void>;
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

  const setActiveStoreId = (storeId: string) => {
    setActiveStoreIdState(storeId);
    localStorage.setItem(ACTIVE_STORE_KEY, storeId);
  };

  const applyAuth = (auth: AuthResponse) => {
    setStoredToken(auth.access_token);
    setUser(auth.user);
    setStores(auth.stores);
    if (auth.stores.length > 0) {
      const exists = auth.stores.some((s) => s.store_id === activeStoreId);
      if (!exists) {
        setActiveStoreId(auth.stores[0].store_id);
      }
    }
  };

  const refreshSession = async () => {
    const token = getStoredToken();
    if (!token) {
      setUser(null);
      setStores([]);
      setLoading(false);
      return;
    }
    try {
      const auth = await apiFetch<AuthResponse>("/auth/me");
      applyAuth(auth);
    } catch {
      setStoredToken(null);
      setUser(null);
      setStores([]);
    } finally {
      setLoading(false);
    }
  };

  const logout = () => {
    setStoredToken(null);
    localStorage.removeItem(ACTIVE_STORE_KEY);
    setUser(null);
    setStores([]);
    setActiveStoreIdState(null);
  };

  useEffect(() => {
    void refreshSession();
  }, []);

  const activeStore = stores.find((s) => s.store_id === activeStoreId) ?? stores[0] ?? null;

  return (
    <AuthContext.Provider
      value={{
        user,
        stores,
        activeStore,
        loading,
        setActiveStoreId,
        applyAuth,
        refreshSession,
        logout,
      }}
    >
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used inside AuthProvider");
  return ctx;
}

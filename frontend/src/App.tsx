import {
  Activity,
  BarChart3,
  Bell,
  Boxes,
  ClipboardList,
  History,
  Landmark,
  LayoutDashboard,
  Lock,
  LogOut,
  Menu,
  Search,
  Settings,
  ShoppingBag,
  Sparkles,
  Truck,
  Users,
  Wifi,
  WifiOff,
  X,
} from "lucide-react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Component, ErrorInfo, lazy, ReactNode, Suspense, useEffect, useRef, useState } from "react";
import { BrowserRouter, NavLink, Navigate, Route, Routes, useLocation, useNavigate } from "react-router-dom";
import { apiFetch, hasPermission, NotificationItem, NotificationPreferences } from "./api/client";
import { AuthProvider, useAuth } from "./context/AuthContext";
import { playNotificationBeep } from "./utils/sound";
import { safeImageUrl } from "./utils/url";
import { AuthPage } from "./pages/AuthPage";

const AccountingPage = lazy(() => import("./pages/AccountingPage").then((m) => ({ default: m.AccountingPage })));
const ActivitySearchPage = lazy(() => import("./pages/ActivitySearchPage").then((m) => ({ default: m.ActivitySearchPage })));
const AiRestockPage = lazy(() => import("./pages/AiRestockPage").then((m) => ({ default: m.AiRestockPage })));
const DashboardPage = lazy(() => import("./pages/DashboardPage").then((m) => ({ default: m.DashboardPage })));
const InventoryPage = lazy(() => import("./pages/InventoryPage").then((m) => ({ default: m.InventoryPage })));
const InvoicesReportsPage = lazy(() => import("./pages/InvoicesReportsPage").then((m) => ({ default: m.InvoicesReportsPage })));
const OrdersHistoryPage = lazy(() => import("./pages/OrdersHistoryPage").then((m) => ({ default: m.OrdersHistoryPage })));
const PartiesPage = lazy(() => import("./pages/PartiesPage").then((m) => ({ default: m.PartiesPage })));
const PosCheckoutPage = lazy(() => import("./pages/PosCheckoutPage").then((m) => ({ default: m.PosCheckoutPage })));
const SettingsSecurityPage = lazy(() => import("./pages/SettingsSecurityPage").then((m) => ({ default: m.SettingsSecurityPage })));
const StaffSettingsPage = lazy(() => import("./pages/StaffSettingsPage").then((m) => ({ default: m.StaffSettingsPage })));
const StockOperationsPage = lazy(() => import("./pages/StockOperationsPage").then((m) => ({ default: m.StockOperationsPage })));
const SyncDevicesPage = lazy(() => import("./pages/SyncDevicesPage").then((m) => ({ default: m.SyncDevicesPage })));

class RouteErrorBoundary extends Component<{ children: ReactNode }, { hasError: boolean }> {
  state = { hasError: false };

  static getDerivedStateFromError(): { hasError: boolean } {
    return { hasError: true };
  }

  componentDidCatch(error: Error, info: ErrorInfo) {
    console.error("Route render error:", error, info);
  }

  render() {
    if (this.state.hasError) {
      return (
        <div className="card" style={{ padding: 24, display: "grid", gap: 12, justifyItems: "start" }}>
          <div style={{ fontWeight: 700, color: "var(--danger)" }}>Failed to load this page.</div>
          <div style={{ fontSize: 13, color: "var(--text-muted)" }}>
            Please check your connection and reload to fetch the latest app bundle.
          </div>
          <button type="button" className="btn btn-primary" onClick={() => window.location.reload()}>
            Reload page
          </button>
        </div>
      );
    }
    return this.props.children;
  }
}

interface SearchResults {
  products: Array<{ id: string; name: string; sku: string | null; unit_price: number; stock_qty: number }>;
  invoices: Array<{ id: string; invoice_number: string; customer_name: string | null; total: number; status: string }>;
  parties: Array<{ id: string; name: string; party_type: string; phone: string | null }>;
}

function AppShell() {
  const {
    user,
    stores,
    activeStore,
    loading,
    isLocked,
    isOnline,
    setActiveStoreId,
    lockApp,
    unlockApp,
    logout,
  } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();
  const queryClient = useQueryClient();
  const searchContainerRef = useRef<HTMLDivElement>(null);
  const notifContainerRef = useRef<HTMLDivElement>(null);

  const [pinInput, setPinInput] = useState("");
  const [pinError, setPinError] = useState<string | null>(null);
  const [isUnlocking, setIsUnlocking] = useState(false);
  const [searchQuery, setSearchQuery] = useState("");
  const [searchResults, setSearchResults] = useState<SearchResults | null>(null);
  const [showSearchDropdown, setShowSearchDropdown] = useState(false);
  const [notifError, setNotifError] = useState<string | null>(null);
  const [isMarkingRead, setIsMarkingRead] = useState(false);
  const [showNotifDrawer, setShowNotifDrawer] = useState(false);
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);

  const activeStoreId = activeStore?.store_id;
  const seenNotifIdsRef = useRef<Set<string>>(new Set());
  const initializedNotifStoreRef = useRef<string | null>(null);

  const {
    data: notifications = [],
    isFetched: notificationsFetched,
    refetch: refetchNotifications,
  } = useQuery<NotificationItem[]>({
    queryKey: ["notifications", activeStoreId],
    queryFn: () => apiFetch<NotificationItem[]>(`/stores/${activeStoreId}/notifications`),
    enabled: Boolean(activeStoreId && user && !isLocked),
    refetchInterval: 60_000,
    refetchOnWindowFocus: true,
  });

  const { data: notifPrefs } = useQuery<NotificationPreferences>({
    queryKey: ["notification-preferences", activeStoreId],
    queryFn: () =>
      apiFetch<NotificationPreferences>(`/stores/${activeStoreId}/notifications/preferences`),
    enabled: Boolean(activeStoreId && user && !isLocked),
  });

  useEffect(() => {
    initializedNotifStoreRef.current = null;
    seenNotifIdsRef.current.clear();
    setShowNotifDrawer(false);
    setShowSearchDropdown(false);
    setSearchQuery("");
    setSearchResults(null);
    setNotifError(null);
    if (!activeStoreId) return;

    const handleRefresh = () => {
      void queryClient.invalidateQueries({ queryKey: ["notifications", activeStoreId] });
      void queryClient.invalidateQueries({ queryKey: ["notification-preferences", activeStoreId] });
    };

    window.addEventListener("pasaley:notifications-refresh", handleRefresh);
    return () => {
      window.removeEventListener("pasaley:notifications-refresh", handleRefresh);
    };
  }, [activeStoreId, queryClient]);

  useEffect(() => {
    if (!activeStoreId || !notificationsFetched) return;
    if (initializedNotifStoreRef.current !== activeStoreId) {
      seenNotifIdsRef.current = new Set(notifications.map((n) => n.id));
      initializedNotifStoreRef.current = activeStoreId;
      return;
    }
    const hasNewUnread = notifications.some(
      (n) => !n.is_read && !seenNotifIdsRef.current.has(n.id)
    );
    for (const n of notifications) {
      seenNotifIdsRef.current.add(n.id);
    }
    if (hasNewUnread && notifPrefs?.sound_enabled) {
      playNotificationBeep();
    }
  }, [activeStoreId, notifications, notificationsFetched, notifPrefs?.sound_enabled]);

  useEffect(() => {
    setShowNotifDrawer(false);
    setShowSearchDropdown(false);
    setMobileMenuOpen(false);
  }, [location.pathname]);

  useEffect(() => {
    if (!showNotifDrawer && !showSearchDropdown && !mobileMenuOpen) return;

    const handleMouseDown = (e: MouseEvent) => {
      const target = e.target as Node;
      if (
        searchContainerRef.current?.contains(target) ||
        notifContainerRef.current?.contains(target)
      ) {
        return;
      }
      setShowNotifDrawer(false);
      setShowSearchDropdown(false);
    };

    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        setShowNotifDrawer(false);
        setShowSearchDropdown(false);
        setMobileMenuOpen(false);
      }
    };

    document.addEventListener("mousedown", handleMouseDown);
    document.addEventListener("keydown", handleKeyDown);
    return () => {
      document.removeEventListener("mousedown", handleMouseDown);
      document.removeEventListener("keydown", handleKeyDown);
    };
  }, [showNotifDrawer, showSearchDropdown, mobileMenuOpen]);

  useEffect(() => {
    if (!activeStoreId || searchQuery.trim().length < 2) {
      setSearchResults(null);
      setShowSearchDropdown(false);
      return;
    }
    let cancelled = false;
    const t = setTimeout(() => {
      apiFetch<SearchResults>(`/stores/${activeStoreId}/search?q=${encodeURIComponent(searchQuery.trim())}`)
        .then((res) => {
          if (cancelled) return;
          setSearchResults(res);
          setShowSearchDropdown(true);
        })
        .catch(() => {
          if (cancelled) return;
          setSearchResults(null);
          setShowSearchDropdown(false);
        });
    }, 220);
    return () => {
      cancelled = true;
      clearTimeout(t);
    };
  }, [searchQuery, activeStoreId]);

  const markAllRead = async () => {
    if (!activeStore || isMarkingRead) return;
    setIsMarkingRead(true);
    setNotifError(null);
    const targetStoreId = activeStore.store_id;
    try {
      await apiFetch(`/stores/${targetStoreId}/notifications/read-all`, { method: "POST" });
      queryClient.setQueryData<NotificationItem[]>(["notifications", targetStoreId], (prev) =>
        (prev ?? []).map((n) => ({ ...n, is_read: true }))
      );
    } catch (err) {
      setNotifError((err as Error).message || "Failed to mark notifications as read.");
    } finally {
      setIsMarkingRead(false);
    }
  };

  const handleUnlock = async (e: React.FormEvent) => {
    e.preventDefault();
    if (isUnlocking) return;
    setPinError(null);
    setIsUnlocking(true);
    try {
      await unlockApp(pinInput);
      setPinInput("");
    } catch (err) {
      setPinError((err as Error).message);
    } finally {
      setIsUnlocking(false);
    }
  };

  const handleLogout = async () => {
    await logout();
    navigate("/", { replace: true });
  };

  if (loading) {
    return (
      <div style={{ minHeight: "100vh", display: "grid", placeItems: "center", color: "var(--text-muted)" }}>
        Loading Pasaley...
      </div>
    );
  }

  if (!user || !activeStore) {
    return <AuthPage />;
  }

  const unreadCount = notifications.filter((n) => !n.is_read).length;

  return (
    <div className="app-shell">
      {isLocked && (
        <div className="modal-backdrop" style={{ zIndex: 100 }}>
          <form className="modal-card" onSubmit={handleUnlock} style={{ textAlign: "center" }}>
            <Lock size={34} color="var(--primary)" style={{ marginBottom: 10 }} />
            <h2 style={{ margin: "0 0 6px" }}>App Locked</h2>
            <p style={{ margin: "0 0 16px", fontSize: 13, color: "var(--text-muted)" }}>
              Enter your security PIN to unlock {activeStore.store_name}.
            </p>
            {pinError && <div style={{ color: "var(--danger)", fontSize: 13, marginBottom: 10 }}>{pinError}</div>}
            <input
              type="password"
              className="input"
              placeholder="Enter PIN"
              value={pinInput}
              onChange={(e) => setPinInput(e.target.value)}
              autoFocus
              style={{ textAlign: "center", fontSize: 18, letterSpacing: 6, marginBottom: 12 }}
            />
            <div style={{ display: "flex", gap: 8 }}>
              <button className="btn btn-primary" type="submit" disabled={isUnlocking} style={{ flex: 1 }}>
                {isUnlocking ? "Unlocking..." : "Unlock"}
              </button>
              <button className="btn btn-secondary" type="button" onClick={() => void handleLogout()}>
                Sign Out
              </button>
            </div>
          </form>
        </div>
      )}

      {mobileMenuOpen && (
        <div
          className="sidebar-backdrop"
          aria-hidden="true"
          onClick={() => setMobileMenuOpen(false)}
        />
      )}

      <aside className={`sidebar ${mobileMenuOpen ? "open" : ""}`}>
        <div className="brand" style={{ justifyContent: "space-between" }}>
          <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
            {safeImageUrl(activeStore.store_photo_url) ? (
              <img
                src={safeImageUrl(activeStore.store_photo_url)!}
                alt={activeStore.store_name}
                style={{ width: 36, height: 36, borderRadius: 10, objectFit: "cover" }}
              />
            ) : (
              <div className="brand-mark" style={{ background: activeStore.theme_color || "var(--primary)" }}>
                P
              </div>
            )}
            <div>
              <div style={{ fontWeight: 800, fontSize: 16 }}>Pasaley</div>
              <div style={{ fontSize: 11, color: "var(--text-muted)" }}>Cloud POS</div>
            </div>
          </div>
          <button
            type="button"
            className="btn btn-secondary sidebar-close"
            aria-label="Close navigation menu"
            onClick={() => setMobileMenuOpen(false)}
            style={{ padding: "6px 8px" }}
          >
            <X size={16} />
          </button>
        </div>

        <nav className="nav-list">
          <div className="nav-group-label">Overview</div>
          <NavLink to="/dashboard" className={({ isActive }) => `nav-item ${isActive ? "active" : ""}`}>
            <LayoutDashboard size={17} /> Dashboard
          </NavLink>

          <div className="nav-group-label">POS & Orders</div>
          <NavLink to="/" end className={({ isActive }) => `nav-item ${isActive ? "active" : ""}`}>
            <ShoppingBag size={17} /> POS Checkout
          </NavLink>
          <NavLink to="/orders" className={({ isActive }) => `nav-item ${isActive ? "active" : ""}`}>
            <History size={17} /> Order History & Returns
          </NavLink>

          <div className="nav-group-label">Catalog & Stock</div>
          <NavLink to="/inventory" className={({ isActive }) => `nav-item ${isActive ? "active" : ""}`}>
            <Boxes size={17} /> Products & Variants
          </NavLink>
          <NavLink to="/stock" className={({ isActive }) => `nav-item ${isActive ? "active" : ""}`}>
            <ClipboardList size={17} /> Stock Operations
          </NavLink>

          <div className="nav-group-label">People & Accounting</div>
          <NavLink to="/parties" className={({ isActive }) => `nav-item ${isActive ? "active" : ""}`}>
            <Truck size={17} /> Suppliers & Customers
          </NavLink>
          <NavLink to="/staff" className={({ isActive }) => `nav-item ${isActive ? "active" : ""}`}>
            <Users size={17} /> Staff & Permissions
          </NavLink>
          {hasPermission(activeStore, "accounting:read") && (
            <NavLink to="/accounting" className={({ isActive }) => `nav-item ${isActive ? "active" : ""}`}>
              <Landmark size={17} /> Cash & Accounting
            </NavLink>
          )}

          <div className="nav-group-label">Reports & AI</div>
          <NavLink to="/reports" className={({ isActive }) => `nav-item ${isActive ? "active" : ""}`}>
            <BarChart3 size={17} /> Reports & Analytics
          </NavLink>
          {hasPermission(activeStore, "ai:propose") && (
            <NavLink to="/ai-restock" className={({ isActive }) => `nav-item ${isActive ? "active" : ""}`}>
              <Sparkles size={17} /> AI Assistant
            </NavLink>
          )}

          <div className="nav-group-label">System & Settings</div>
          {hasPermission(activeStore, "audit:read") && (
            <NavLink to="/activity" className={({ isActive }) => `nav-item ${isActive ? "active" : ""}`}>
              <Activity size={17} /> Activity & Audit
            </NavLink>
          )}
          <NavLink to="/sync" className={({ isActive }) => `nav-item ${isActive ? "active" : ""}`}>
            <Wifi size={17} /> Sync & Devices
          </NavLink>
          <NavLink to="/settings" className={({ isActive }) => `nav-item ${isActive ? "active" : ""}`}>
            <Settings size={17} /> Settings & Security
          </NavLink>
        </nav>

        <div style={{ borderTop: "1px solid var(--border)", paddingTop: 12 }}>
          <div style={{ fontSize: 13, fontWeight: 600 }}>{user.full_name}</div>
          <div style={{ fontSize: 11, color: "var(--text-muted)", marginBottom: 10 }}>
            {user.email} · {activeStore.role}
          </div>
          <button className="btn btn-secondary" style={{ width: "100%" }} onClick={() => void handleLogout()}>
            <LogOut size={15} /> Sign Out
          </button>
        </div>
      </aside>

      <div className="main-area">
        <header className="topbar">
          <div className="topbar-left">
            <button
              type="button"
              className="btn btn-secondary menu-toggle"
              aria-label="Open navigation menu"
              aria-expanded={mobileMenuOpen}
              onClick={() => setMobileMenuOpen((v) => !v)}
              style={{ padding: "8px 10px" }}
            >
              <Menu size={18} />
            </button>
            <div style={{ minWidth: 0 }}>
              <div style={{ fontWeight: 700, fontSize: 16, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                {activeStore.store_name}
              </div>
              <div style={{ fontSize: 12, color: "var(--text-muted)" }}>
                Role: {activeStore.role.toUpperCase()} · {activeStore.currency_code}
              </div>
            </div>
          </div>

          <div ref={searchContainerRef} className="topbar-search" style={{ position: "relative" }}>
            <div style={{ display: "flex", alignItems: "center", position: "relative" }}>
              <Search size={15} style={{ position: "absolute", left: 10, color: "var(--text-muted)" }} />
              <input
                className="input"
                style={{ paddingLeft: 32 }}
                placeholder="Search products, invoices, suppliers..."
                aria-label="Global search"
                value={searchQuery}
                onFocus={() => {
                  setShowNotifDrawer(false);
                  if (searchResults && searchQuery.trim().length >= 2) {
                    setShowSearchDropdown(true);
                  }
                }}
                onChange={(e) => {
                  setShowNotifDrawer(false);
                  setSearchQuery(e.target.value);
                }}
              />
            </div>
            {showSearchDropdown && searchResults && (
              <div className="search-dropdown">
                {searchResults.products.length === 0 &&
                searchResults.invoices.length === 0 &&
                searchResults.parties.length === 0 ? (
                  <div style={{ padding: 10, fontSize: 13, color: "var(--text-muted)" }}>No matches found.</div>
                ) : (
                  <>
                    {searchResults.products.map((p) => (
                      <button
                        type="button"
                        key={p.id}
                        className="search-dropdown-item"
                        onClick={() => {
                          setSearchQuery("");
                          setShowSearchDropdown(false);
                          navigate(`/inventory?q=${encodeURIComponent(p.name)}`);
                        }}
                      >
                        <strong>Product:</strong> {p.name} ({p.stock_qty} in stock)
                      </button>
                    ))}
                    {searchResults.invoices.map((i) => (
                      <button
                        type="button"
                        key={i.id}
                        className="search-dropdown-item"
                        onClick={() => {
                          setSearchQuery("");
                          setShowSearchDropdown(false);
                          navigate(`/orders?q=${encodeURIComponent(i.invoice_number)}`);
                        }}
                      >
                        <strong>Order:</strong> {i.invoice_number} · {activeStore.currency_code} {Number(i.total).toFixed(2)} ({i.status})
                      </button>
                    ))}
                    {searchResults.parties.map((pt) => (
                      <button
                        type="button"
                        key={pt.id}
                        className="search-dropdown-item"
                        onClick={() => {
                          setSearchQuery("");
                          setShowSearchDropdown(false);
                          navigate(`/parties?tab=${encodeURIComponent(pt.party_type)}&q=${encodeURIComponent(pt.name)}`);
                        }}
                      >
                        <strong>{pt.party_type}:</strong> {pt.name}
                      </button>
                    ))}
                  </>
                )}
              </div>
            )}
          </div>

          <div className="topbar-actions">
            <span className={`badge ${isOnline ? "badge-success" : "badge-danger"}`} title="Connection Status">
              {isOnline ? <Wifi size={12} /> : <WifiOff size={12} />} {isOnline ? "Online" : "Offline"}
            </span>

            <div ref={notifContainerRef} className="notif-wrapper">
              <button
                className="btn btn-secondary"
                aria-label={unreadCount > 0 ? `Notifications (${unreadCount} unread)` : "Notifications"}
                aria-expanded={showNotifDrawer}
                aria-haspopup="true"
                onClick={() => {
                  setShowSearchDropdown(false);
                  setNotifError(null);
                  const next = !showNotifDrawer;
                  setShowNotifDrawer(next);
                  if (next) {
                    void refetchNotifications();
                  }
                }}
                style={{ position: "relative", padding: "8px 10px" }}
                title="Notifications"
              >
                <Bell size={16} />
                {unreadCount > 0 && (
                  <span
                    style={{
                      position: "absolute",
                      top: -4,
                      right: -4,
                      background: "var(--danger)",
                      color: "#fff",
                      fontSize: 10,
                      borderRadius: 999,
                      padding: "1px 5px",
                      fontWeight: 700,
                    }}
                  >
                    {unreadCount}
                  </span>
                )}
              </button>

              {showNotifDrawer && (
                <div className="search-dropdown notif-dropdown">
                  <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", padding: "4px 6px 8px" }}>
                    <strong style={{ fontSize: 13 }}>Notifications</strong>
                    <button className="btn btn-secondary" style={{ padding: "3px 8px", fontSize: 11 }} onClick={markAllRead} disabled={isMarkingRead}>
                      Mark all read
                    </button>
                  </div>
                  {notifError && (
                    <div
                      role="alert"
                      style={{
                        padding: "6px 8px",
                        marginBottom: 6,
                        borderRadius: 8,
                        background: "var(--danger-soft)",
                        color: "var(--danger)",
                        fontSize: 12,
                      }}
                    >
                      {notifError}
                    </div>
                  )}
                  {notifications.length === 0 ? (
                    <div style={{ padding: 12, fontSize: 12, color: "var(--text-muted)" }}>No notifications yet.</div>
                  ) : (
                    notifications.slice(0, 12).map((n) => (
                      <div
                        key={n.id}
                        style={{
                          padding: 8,
                          borderRadius: 8,
                          marginBottom: 4,
                          background: n.is_read ? "transparent" : "var(--primary-soft)",
                          fontSize: 12,
                        }}
                      >
                        <div style={{ fontWeight: 700 }}>{n.title}</div>
                        <div style={{ color: "var(--text-muted)" }}>{n.message}</div>
                      </div>
                    ))
                  )}
                </div>
              )}
            </div>

            {user.app_lock_enabled && (
              <button
                className="btn btn-secondary"
                aria-label="Lock app"
                onClick={lockApp}
                style={{ padding: "8px 10px" }}
                title="Lock App"
              >
                <Lock size={16} />
              </button>
            )}

            <select
              className="select store-select"
              aria-label="Select active store"
              value={activeStore.store_id}
              onChange={(e) => {
                setActiveStoreId(e.target.value);
                if (location.search) {
                  navigate(location.pathname, { replace: true });
                }
              }}
            >
              {stores.map((s) => (
                <option key={s.store_id} value={s.store_id}>
                  {s.store_name} ({s.role})
                </option>
              ))}
            </select>
          </div>
        </header>

        <main className="page-content">
          <RouteErrorBoundary key={location.pathname}>
            <Suspense
              fallback={
                <div className="card" style={{ padding: 24, color: "var(--text-muted)" }}>
                  Loading page...
                </div>
              }
            >
              <Routes>
                <Route path="/" element={<PosCheckoutPage />} />
                <Route path="/dashboard" element={<DashboardPage />} />
                <Route path="/orders" element={<OrdersHistoryPage />} />
                <Route path="/inventory" element={<InventoryPage />} />
                <Route path="/stock" element={<StockOperationsPage />} />
                <Route path="/parties" element={<PartiesPage />} />
                <Route path="/staff" element={<StaffSettingsPage />} />
                <Route path="/accounting" element={<AccountingPage />} />
                <Route path="/reports" element={<InvoicesReportsPage />} />
                <Route
                  path="/ai-restock"
                  element={hasPermission(activeStore, "ai:propose") ? <AiRestockPage /> : <Navigate to="/" replace />}
                />
                <Route path="/activity" element={<ActivitySearchPage />} />
                <Route path="/sync" element={<SyncDevicesPage />} />
                <Route path="/settings" element={<SettingsSecurityPage />} />
                <Route path="*" element={<Navigate to="/" replace />} />
              </Routes>
            </Suspense>
          </RouteErrorBoundary>
        </main>
      </div>
    </div>
  );
}

export default function App() {
  return (
    <AuthProvider>
      <BrowserRouter>
        <AppShell />
      </BrowserRouter>
    </AuthProvider>
  );
}

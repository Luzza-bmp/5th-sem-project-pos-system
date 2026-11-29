import { BarChart3, Boxes, LogOut, ShoppingBag, Sparkles, Users } from "lucide-react";
import { BrowserRouter, NavLink, Navigate, Route, Routes } from "react-router-dom";
import { AuthProvider, useAuth } from "./context/AuthContext";
import { AiRestockPage } from "./pages/AiRestockPage";
import { AuthPage } from "./pages/AuthPage";
import { InventoryPage } from "./pages/InventoryPage";
import { InvoicesReportsPage } from "./pages/InvoicesReportsPage";
import { PosCheckoutPage } from "./pages/PosCheckoutPage";
import { StaffSettingsPage } from "./pages/StaffSettingsPage";

function AppShell() {
  const { user, stores, activeStore, loading, setActiveStoreId, logout } = useAuth();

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

  return (
    <div className="app-shell">
      <aside className="sidebar">
        <div className="brand">
          <div className="brand-mark" style={{ background: activeStore.theme_color || "var(--primary)" }}>
            P
          </div>
          <div>
            <div style={{ fontWeight: 800, fontSize: 16 }}>Pasaley</div>
            <div style={{ fontSize: 11, color: "var(--text-muted)" }}>Cloud POS</div>
          </div>
        </div>

        <nav className="nav-list">
          <NavLink to="/" end className={({ isActive }) => `nav-item ${isActive ? "active" : ""}`}>
            <ShoppingBag size={18} /> POS Checkout
          </NavLink>
          <NavLink to="/inventory" className={({ isActive }) => `nav-item ${isActive ? "active" : ""}`}>
            <Boxes size={18} /> Inventory & Ledger
          </NavLink>
          {activeStore.role !== "cashier" && (
            <NavLink to="/ai-restock" className={({ isActive }) => `nav-item ${isActive ? "active" : ""}`}>
              <Sparkles size={18} /> AI Restocking
            </NavLink>
          )}
          <NavLink to="/reports" className={({ isActive }) => `nav-item ${isActive ? "active" : ""}`}>
            <BarChart3 size={18} /> Invoices & Reports
          </NavLink>
          <NavLink to="/staff" className={({ isActive }) => `nav-item ${isActive ? "active" : ""}`}>
            <Users size={18} /> Stores & Staff
          </NavLink>
        </nav>

        <div style={{ borderTop: "1px solid var(--border)", paddingTop: 12 }}>
          <div style={{ fontSize: 13, fontWeight: 600 }}>{user.full_name}</div>
          <div style={{ fontSize: 11, color: "var(--text-muted)", marginBottom: 10 }}>
            {user.email} · {activeStore.role}
          </div>
          <button className="btn btn-secondary" style={{ width: "100%" }} onClick={logout}>
            <LogOut size={15} /> Sign Out
          </button>
        </div>
      </aside>

      <div className="main-area">
        <header className="topbar">
          <div>
            <div style={{ fontWeight: 700, fontSize: 16 }}>{activeStore.store_name}</div>
            <div style={{ fontSize: 12, color: "var(--text-muted)" }}>
              Tenant ID: {activeStore.store_id.slice(0, 8)}… · Role: {activeStore.role.toUpperCase()}
            </div>
          </div>

          <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
            <label style={{ fontSize: 12, color: "var(--text-muted)" }}>Active Store:</label>
            <select
              className="select"
              style={{ width: 210 }}
              value={activeStore.store_id}
              onChange={(e) => setActiveStoreId(e.target.value)}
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
          <Routes>
            <Route path="/" element={<PosCheckoutPage />} />
            <Route path="/inventory" element={<InventoryPage />} />
            <Route path="/ai-restock" element={<AiRestockPage />} />
            <Route path="/reports" element={<InvoicesReportsPage />} />
            <Route path="/staff" element={<StaffSettingsPage />} />
            <Route path="*" element={<Navigate to="/" replace />} />
          </Routes>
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

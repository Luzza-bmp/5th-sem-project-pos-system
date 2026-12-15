import { KeyRound, LifeBuoy, Lock, Mail, Palette, Save, Store as StoreIcon } from "lucide-react";
import { useEffect, useState } from "react";
import { apiFetch, SupportTicket } from "../api/client";
import { useAuth } from "../context/AuthContext";
import { THEME_PRESETS, applyThemeColor } from "../utils/theme";

const COLOR_PRESETS = THEME_PRESETS.map((p) => p.value);

export function SettingsSupportPage() {
  const { user, activeStore, refreshSession, lockApp } = useAuth();
  const [storeName, setStoreName] = useState(activeStore?.store_name || "");
  const [themeColor, setThemeColor] = useState(activeStore?.theme_color || "#D81B60");
  const [supportEmail, setSupportEmail] = useState(activeStore?.support_email || "support@pasaley.np");
  const [storePhotoUrl, setStorePhotoUrl] = useState(activeStore?.store_photo_url || "");
  const [currencyCode, setCurrencyCode] = useState(activeStore?.currency_code || "NPR");
  const [address, setAddress] = useState(activeStore?.address || "");
  const [storePhone, setStorePhone] = useState(activeStore?.phone || "");
  const [businessCategory, setBusinessCategory] = useState(activeStore?.business_category || "");
  const [taxRate, setTaxRate] = useState(activeStore?.tax_rate != null ? String(activeStore.tax_rate) : "0");
  const [isTaxInclusive, setIsTaxInclusive] = useState(Boolean(activeStore?.is_tax_inclusive));

  const [fullName, setFullName] = useState(user?.full_name || "");
  const [phone, setPhone] = useState(user?.phone || "");

  const [pin, setPin] = useState("");
  const [appLockEnabled, setAppLockEnabled] = useState(Boolean(user?.app_lock_enabled));
  const [currentPassword, setCurrentPassword] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");

  const [tickets, setTickets] = useState<SupportTicket[]>([]);
  const [ticketSubject, setTicketSubject] = useState("");
  const [ticketCategory, setTicketCategory] = useState<"bug" | "billing" | "feature" | "other">("bug");
  const [ticketDesc, setTicketDesc] = useState("");

  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const storeId = activeStore?.store_id;

  useEffect(() => {
    if (!activeStore) return;
    setStoreName(activeStore.store_name);
    setThemeColor(activeStore.theme_color);
    setSupportEmail(activeStore.support_email || "support@pasaley.np");
    setStorePhotoUrl(activeStore.store_photo_url || "");
    setCurrencyCode(activeStore.currency_code);
    setAddress(activeStore.address || "");
    setStorePhone(activeStore.phone || "");
    setBusinessCategory(activeStore.business_category || "");
    setTaxRate(activeStore.tax_rate != null ? String(activeStore.tax_rate) : "0");
    setIsTaxInclusive(Boolean(activeStore.is_tax_inclusive));
  }, [activeStore]);

  useEffect(() => {
    applyThemeColor(themeColor);
    return () => {
      applyThemeColor(activeStore?.theme_color);
    };
  }, [themeColor, activeStore?.theme_color]);

  useEffect(() => {
    if (!storeId) return;
    apiFetch<SupportTicket[]>(`/stores/${storeId}/support/tickets`)
      .then(setTickets)
      .catch(() => {});
  }, [storeId]);

  if (!activeStore || !user) return null;

  const handleSaveStore = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setMessage(null);
    const trimmedTaxRate = taxRate.trim();
    const parsedTaxRate = Number(trimmedTaxRate === "" ? "0" : trimmedTaxRate);
    if (!Number.isFinite(parsedTaxRate) || parsedTaxRate < 0 || parsedTaxRate > 100) {
      setError("Tax rate must be a number between 0 and 100.");
      return;
    }
    try {
      await apiFetch(`/stores/${activeStore.store_id}`, {
        method: "PATCH",
        body: JSON.stringify({
          name: storeName,
          theme_color: themeColor,
          support_email: supportEmail.trim() || null,
          store_photo_url: storePhotoUrl.trim() || null,
          currency_code: currencyCode,
          address: address.trim() || null,
          phone: storePhone.trim() || null,
          business_category: businessCategory.trim() || null,
          tax_rate: parsedTaxRate,
          is_tax_inclusive: isTaxInclusive,
        }),
      });
      await refreshSession();
      setMessage("Store settings & color preferences saved.");
    } catch (err) {
      setError((err as Error).message);
    }
  };

  const handleSaveProfile = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setMessage(null);
    try {
      await apiFetch("/auth/profile", {
        method: "PATCH",
        body: JSON.stringify({ full_name: fullName, phone: phone || null }),
      });
      await refreshSession();
      setMessage("Profile updated.");
    } catch (err) {
      setError((err as Error).message);
    }
  };

  const handleSavePin = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setMessage(null);
    try {
      await apiFetch("/auth/pin", {
        method: "POST",
        body: JSON.stringify({ pin: pin || undefined, app_lock_enabled: appLockEnabled }),
      });
      setPin("");
      await refreshSession();
      setMessage("PIN & App Lock preferences updated.");
    } catch (err) {
      setError((err as Error).message);
    }
  };

  const handleChangePassword = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setMessage(null);
    if (newPassword.length < 8 || newPassword.length > 72) {
      setError("New password must be between 8 and 72 characters.");
      return;
    }
    if (!/[A-Z]/.test(newPassword) || !/[a-z]/.test(newPassword) || !/[0-9]/.test(newPassword)) {
      setError("New password must include uppercase, lowercase, and a digit.");
      return;
    }
    if (newPassword !== confirmPassword) {
      setError("New password and confirmation do not match.");
      return;
    }
    try {
      await apiFetch<void>("/auth/change-password", {
        method: "POST",
        body: JSON.stringify({
          current_password: currentPassword,
          new_password: newPassword,
        }),
      });
      setCurrentPassword("");
      setNewPassword("");
      setConfirmPassword("");
      setMessage("Password changed. Other sessions have been signed out.");
    } catch (err) {
      setError((err as Error).message);
    }
  };

  const handleSubmitTicket = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setMessage(null);
    try {
      const created = await apiFetch<SupportTicket>(`/stores/${activeStore.store_id}/support/tickets`, {
        method: "POST",
        body: JSON.stringify({
          subject: ticketSubject,
          category: ticketCategory,
          description: ticketDesc,
        }),
      });
      setTickets((prev) => [created, ...prev]);
      setTicketSubject("");
      setTicketDesc("");
      setMessage("Issue report submitted to support.");
    } catch (err) {
      setError((err as Error).message);
    }
  };

  return (
    <div style={{ display: "grid", gap: 18 }}>
      <div>
        <h2 style={{ margin: 0 }}>Settings, Security & Support</h2>
        <div style={{ fontSize: 13, color: "var(--text-muted)" }}>
          Store settings, photo & color preferences, PIN application lock, support email, and issue reporting.
        </div>
      </div>

      {error && <div className="badge badge-danger">{error}</div>}
      {message && <div className="badge badge-success">{message}</div>}

      <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(320px, 1fr))", gap: 16 }}>
        <form className="card" style={{ padding: 18, display: "grid", gap: 10 }} onSubmit={handleSaveStore}>
          <div style={{ fontWeight: 700, display: "flex", alignItems: "center", gap: 8 }}>
            <StoreIcon size={17} /> Store Settings & Photo
          </div>
          <input className="input" placeholder="Store Name" value={storeName} onChange={(e) => setStoreName(e.target.value)} required />
          <input className="input" placeholder="Business Category (e.g., Retail & Grocery)" maxLength={100} value={businessCategory} onChange={(e) => setBusinessCategory(e.target.value)} />
          <input className="input" placeholder="Store Address" maxLength={255} value={address} onChange={(e) => setAddress(e.target.value)} />
          <div style={{ display: "grid", gridTemplateColumns: "1fr 120px", gap: 8 }}>
            <input className="input" placeholder="Store Phone" maxLength={30} value={storePhone} onChange={(e) => setStorePhone(e.target.value)} />
            <input
              className="input"
              type="number"
              min={0}
              max={100}
              step="0.01"
              placeholder="Tax Rate (%)"
              aria-label="Default Tax Rate (%)"
              value={taxRate}
              onChange={(e) => setTaxRate(e.target.value)}
            />
          </div>
          <label style={{ display: "flex", alignItems: "center", gap: 8, fontSize: 13, cursor: "pointer" }}>
            <input
              type="checkbox"
              aria-label="Tax Inclusive Pricing"
              checked={isTaxInclusive}
              onChange={(e) => setIsTaxInclusive(e.target.checked)}
            />
            Prices include tax (tax-inclusive)
          </label>
          <div style={{ fontSize: 12, color: "var(--text-muted)" }}>
            Default tax rate (%) is automatically applied to sales at POS checkout (can be overridden per cart).
          </div>
          <input className="input" placeholder="Store Photo URL (https://...)" value={storePhotoUrl} onChange={(e) => setStorePhotoUrl(e.target.value)} />
          <div style={{ display: "grid", gridTemplateColumns: "1fr 110px", gap: 8 }}>
            <input className="input" placeholder="Support Email" value={supportEmail} onChange={(e) => setSupportEmail(e.target.value)} />
            <select className="select" value={currencyCode} onChange={(e) => setCurrencyCode(e.target.value)}>
              <option value="NPR">NPR</option>
              <option value="USD">USD</option>
              <option value="INR">INR</option>
            </select>
          </div>

          <div style={{ fontSize: 13, fontWeight: 600, display: "flex", alignItems: "center", gap: 6, marginTop: 4 }}>
            <Palette size={15} /> Color Preference
          </div>
          <div style={{ display: "flex", gap: 8, alignItems: "center" }}>
            {COLOR_PRESETS.map((c) => (
              <button
                key={c}
                type="button"
                onClick={() => setThemeColor(c)}
                style={{
                  width: 28,
                  height: 28,
                  borderRadius: "50%",
                  background: c,
                  border: themeColor === c ? "3px solid #18181b" : "2px solid #fff",
                  cursor: "pointer",
                }}
              />
            ))}
            <input
              type="color"
              value={themeColor}
              onChange={(e) => setThemeColor(e.target.value)}
              style={{ width: 36, height: 28, border: "none", background: "transparent", cursor: "pointer" }}
            />
          </div>

          <button className="btn btn-primary" type="submit" disabled={activeStore.role !== "owner"}>
            <Save size={15} /> {activeStore.role === "owner" ? "Save Store Settings" : "Owner Only"}
          </button>
        </form>

        <div style={{ display: "grid", gap: 16 }}>
          <form className="card" style={{ padding: 18, display: "grid", gap: 10 }} onSubmit={handleSaveProfile}>
            <div style={{ fontWeight: 700 }}>Owner / Staff Profile</div>
            <input className="input" placeholder="Full Name" value={fullName} onChange={(e) => setFullName(e.target.value)} required />
            <input className="input" placeholder="Phone Number" value={phone} onChange={(e) => setPhone(e.target.value)} />
            <button className="btn btn-secondary" type="submit">
              Update Profile
            </button>
          </form>

          <form className="card" style={{ padding: 18, display: "grid", gap: 10 }} onSubmit={handleSavePin}>
            <div style={{ fontWeight: 700, display: "flex", alignItems: "center", gap: 8 }}>
              <Lock size={16} /> Application Lock & PIN Security
            </div>
            <input
              className="input"
              type="password"
              placeholder="Set new 4-6 digit PIN"
              value={pin}
              onChange={(e) => setPin(e.target.value)}
            />
            <label style={{ display: "flex", alignItems: "center", gap: 8, fontSize: 13 }}>
              <input type="checkbox" checked={appLockEnabled} onChange={(e) => setAppLockEnabled(e.target.checked)} />
              Enable Application Lock
            </label>
            <div style={{ display: "flex", gap: 8 }}>
              <button className="btn btn-primary" type="submit">
                Save PIN Settings
              </button>
              {user.app_lock_enabled && (
                <button className="btn btn-secondary" type="button" onClick={lockApp}>
                  Lock Now
                </button>
              )}
            </div>
          </form>

          <form className="card" style={{ padding: 18, display: "grid", gap: 10 }} onSubmit={handleChangePassword}>
            <div style={{ fontWeight: 700, display: "flex", alignItems: "center", gap: 8 }}>
              <KeyRound size={16} /> Change Password
            </div>
            <input
              className="input"
              type="password"
              placeholder="Current Password"
              value={currentPassword}
              onChange={(e) => setCurrentPassword(e.target.value)}
              required
            />
            <input
              className="input"
              type="password"
              placeholder="New Password (8+ chars, upper, lower, digit)"
              value={newPassword}
              onChange={(e) => setNewPassword(e.target.value)}
              required
            />
            <input
              className="input"
              type="password"
              placeholder="Confirm New Password"
              value={confirmPassword}
              onChange={(e) => setConfirmPassword(e.target.value)}
              required
            />
            <button className="btn btn-secondary" type="submit">
              Update Password
            </button>
          </form>
        </div>
      </div>

      <div className="card" style={{ padding: 18 }}>
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 10, marginBottom: 12 }}>
          <div style={{ fontWeight: 700, display: "flex", alignItems: "center", gap: 8 }}>
            <LifeBuoy size={17} /> Support & Issue Reporting
          </div>
          <a href={`mailto:${supportEmail}`} className="btn btn-secondary" style={{ textDecoration: "none", fontSize: 13 }}>
            <Mail size={14} /> Email {supportEmail}
          </a>
        </div>

        <form style={{ display: "grid", gap: 10, marginBottom: 16 }} onSubmit={handleSubmitTicket}>
          <div style={{ display: "grid", gridTemplateColumns: "1fr 160px", gap: 10 }}>
            <input
              className="input"
              placeholder="Issue Subject"
              value={ticketSubject}
              onChange={(e) => setTicketSubject(e.target.value)}
              required
            />
            <select className="select" value={ticketCategory} onChange={(e) => setTicketCategory(e.target.value as typeof ticketCategory)}>
              <option value="bug">Bug Report</option>
              <option value="billing">Billing</option>
              <option value="feature">Feature Request</option>
              <option value="other">Other</option>
            </select>
          </div>
          <textarea
            className="input"
            rows={3}
            placeholder="Describe the issue..."
            value={ticketDesc}
            onChange={(e) => setTicketDesc(e.target.value)}
            required
          />
          <button className="btn btn-primary" type="submit" style={{ width: "fit-content" }}>
            Submit Issue Report
          </button>
        </form>

        {tickets.length > 0 && (
          <div style={{ display: "grid", gap: 8 }}>
            {tickets.map((t) => (
              <div key={t.id} style={{ padding: 10, border: "1px solid var(--border)", borderRadius: 10, fontSize: 13 }}>
                <div style={{ display: "flex", justifyContent: "space-between" }}>
                  <strong>{t.subject}</strong>
                  <span className="badge badge-info">{t.status}</span>
                </div>
                <div style={{ color: "var(--text-muted)", marginTop: 4 }}>{t.description}</div>
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}

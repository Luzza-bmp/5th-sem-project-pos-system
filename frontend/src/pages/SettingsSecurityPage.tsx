import { useQueryClient } from "@tanstack/react-query";
import { KeyRound, Lock, Palette, Save, Store as StoreIcon } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { apiFetch, setStoredToken, User } from "../api/client";
import { useAuth } from "../context/AuthContext";
import { THEME_PRESETS, applyThemeColor } from "../utils/theme";
import { safeImageUrl } from "../utils/url";

const COLOR_PRESETS = THEME_PRESETS.map((p) => p.value);

export function SettingsSecurityPage() {
  const { user, activeStore, refreshSession, lockApp, logout } = useAuth();
  const queryClient = useQueryClient();
  const [storeName, setStoreName] = useState(activeStore?.store_name || "");
  const [themeColor, setThemeColor] = useState(activeStore?.theme_color || "#D81B60");
  const [storePhotoUrl, setStorePhotoUrl] = useState(activeStore?.store_photo_url || "");
  const [currencyCode, setCurrencyCode] = useState(activeStore?.currency_code || "NPR");
  const [address, setAddress] = useState(activeStore?.address || "");
  const [storePhone, setStorePhone] = useState(activeStore?.phone || "");
  const [businessCategory, setBusinessCategory] = useState(activeStore?.business_category || "");
  const [taxRate, setTaxRate] = useState(activeStore?.tax_rate != null ? String(activeStore.tax_rate) : "0");
  const [isTaxInclusive, setIsTaxInclusive] = useState(Boolean(activeStore?.is_tax_inclusive));

  const [fullName, setFullName] = useState(user?.full_name || "");
  const [phone, setPhone] = useState(user?.phone || "");
  const [isSavingStore, setIsSavingStore] = useState(false);
  const [isSavingProfile, setIsSavingProfile] = useState(false);

  const [pin, setPin] = useState("");
  const [pinCurrentPassword, setPinCurrentPassword] = useState("");
  const [appLockEnabled, setAppLockEnabled] = useState(Boolean(user?.app_lock_enabled));
  const [isSavingPin, setIsSavingPin] = useState(false);
  const [currentPassword, setCurrentPassword] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [isChangingPassword, setIsChangingPassword] = useState(false);
  const [pendingLogout, setPendingLogout] = useState(false);
  const logoutTimerRef = useRef<number | null>(null);
  const pendingLogoutRef = useRef(false);

  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const storeId = activeStore?.store_id;
  const activeStoreIdRef = useRef(storeId);
  activeStoreIdRef.current = storeId;
  const isOwner = activeStore?.role === "owner";
  const storeSettingsDisabled = !isOwner || isSavingStore || pendingLogout;

  useEffect(() => {
    setMessage(null);
    setError(null);
  }, [storeId]);

  useEffect(() => {
    if (!activeStore) return;
    setStoreName(activeStore.store_name);
    setThemeColor(activeStore.theme_color);
    setStorePhotoUrl(activeStore.store_photo_url || "");
    setCurrencyCode(activeStore.currency_code);
    setAddress(activeStore.address || "");
    setStorePhone(activeStore.phone || "");
    setBusinessCategory(activeStore.business_category || "");
    setTaxRate(activeStore.tax_rate != null ? String(activeStore.tax_rate) : "0");
    setIsTaxInclusive(Boolean(activeStore.is_tax_inclusive));
  }, [activeStore]);

  const userId = user?.id;
  const userFullName = user?.full_name;
  const userPhone = user?.phone;
  const userAppLockEnabled = user?.app_lock_enabled;

  useEffect(() => {
    if (!userId) return;
    setFullName(userFullName || "");
    setPhone(userPhone || "");
    setAppLockEnabled(Boolean(userAppLockEnabled));
  }, [userId, userFullName, userPhone, userAppLockEnabled]);

  useEffect(() => {
    applyThemeColor(isOwner ? themeColor : activeStore?.theme_color);
    return () => {
      applyThemeColor(activeStore?.theme_color);
    };
  }, [isOwner, themeColor, activeStore?.theme_color]);

  useEffect(() => {
    return () => {
      if (logoutTimerRef.current !== null) {
        window.clearTimeout(logoutTimerRef.current);
        logoutTimerRef.current = null;
      }
      if (pendingLogoutRef.current) {
        pendingLogoutRef.current = false;
        void logout();
      }
    };
  }, [logout]);

  if (!activeStore || !user) return null;

  const handleSaveStore = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!isOwner || isSavingStore || pendingLogout) return;
    setError(null);
    setMessage(null);
    const trimmedTaxRate = taxRate.trim();
    const parsedTaxRate = Number(trimmedTaxRate === "" ? "0" : trimmedTaxRate);
    if (!Number.isFinite(parsedTaxRate) || parsedTaxRate < 0 || parsedTaxRate > 100) {
      setError("Tax rate must be a number between 0 and 100.");
      return;
    }
    const trimmedStorePhoto = storePhotoUrl.trim();
    if (trimmedStorePhoto && !safeImageUrl(trimmedStorePhoto)) {
      setError("Store Photo URL must be a valid http(s):// URL or raster data:image/* URL.");
      return;
    }
    const targetStoreId = activeStore.store_id;
    setIsSavingStore(true);
    try {
      await apiFetch(`/stores/${targetStoreId}`, {
        method: "PATCH",
        body: JSON.stringify({
          name: storeName,
          theme_color: themeColor,
          store_photo_url: storePhotoUrl.trim() || null,
          currency_code: currencyCode,
          address: address.trim() || null,
          phone: storePhone.trim() || null,
          business_category: businessCategory.trim() || null,
          tax_rate: parsedTaxRate,
          is_tax_inclusive: isTaxInclusive,
        }),
      });
      void queryClient.invalidateQueries({ queryKey: ["summary", targetStoreId] });
      void queryClient.invalidateQueries({ queryKey: ["analytics", targetStoreId] });
      await refreshSession();
      if (activeStoreIdRef.current !== targetStoreId) return;
      setMessage("Store settings & color preferences saved.");
    } catch (err) {
      if (activeStoreIdRef.current !== targetStoreId) return;
      setError((err as Error).message);
    } finally {
      setIsSavingStore(false);
    }
  };

  const handleSaveProfile = async (e: React.FormEvent) => {
    e.preventDefault();
    if (isSavingProfile || pendingLogout) return;
    setError(null);
    setMessage(null);
    setIsSavingProfile(true);
    try {
      await apiFetch("/auth/profile", {
        method: "PATCH",
        body: JSON.stringify({ full_name: fullName, phone: phone || null }),
      });
      await refreshSession();
      setMessage("Profile updated.");
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setIsSavingProfile(false);
    }
  };

  const handleSavePin = async (e: React.FormEvent) => {
    e.preventDefault();
    if (isSavingPin || pendingLogout) return;
    setError(null);
    setMessage(null);
    const trimmedPin = pin.trim();
    if (trimmedPin && !/^\d{4,6}$/.test(trimmedPin)) {
      setError("PIN must be 4 to 6 digits.");
      return;
    }
    if (appLockEnabled && !user.app_lock_enabled && !trimmedPin) {
      setError("Please enter a 4-6 digit PIN to enable Application Lock.");
      return;
    }
    setIsSavingPin(true);
    try {
      const updatedUser = await apiFetch<User>("/auth/pin", {
        method: "POST",
        body: JSON.stringify({
          pin: trimmedPin || undefined,
          app_lock_enabled: appLockEnabled,
          current_password: pinCurrentPassword,
        }),
      });
      const actualEnabled = Boolean(updatedUser?.app_lock_enabled);
      setAppLockEnabled(actualEnabled);
      setPin("");
      setPinCurrentPassword("");
      await refreshSession();
      if (appLockEnabled && !actualEnabled) {
        setError("Application Lock could not be enabled without a PIN.");
      } else {
        setMessage("PIN & App Lock preferences updated.");
      }
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setIsSavingPin(false);
    }
  };

  const triggerImmediateLogout = async () => {
    if (logoutTimerRef.current !== null) {
      window.clearTimeout(logoutTimerRef.current);
      logoutTimerRef.current = null;
    }
    if (!pendingLogoutRef.current) return;
    pendingLogoutRef.current = false;
    setPendingLogout(false);
    await logout();
  };

  const handleChangePassword = async (e: React.FormEvent) => {
    e.preventDefault();
    if (isChangingPassword || pendingLogout) return;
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
    setIsChangingPassword(true);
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
      setStoredToken(null);
      pendingLogoutRef.current = true;
      setPendingLogout(true);
      setMessage("Password changed successfully. Signing you out in a moment...");
      logoutTimerRef.current = window.setTimeout(() => {
        logoutTimerRef.current = null;
        if (pendingLogoutRef.current) {
          pendingLogoutRef.current = false;
          setPendingLogout(false);
          void logout();
        }
      }, 2500);
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setIsChangingPassword(false);
    }
  };

  return (
    <div style={{ display: "grid", gap: 18 }}>
      <div>
        <h2 style={{ margin: 0 }}>Settings & Security</h2>
        <div style={{ fontSize: 13, color: "var(--text-muted)" }}>
          Store settings, photo & color preferences, PIN application lock, and password management.
        </div>
      </div>

      {error && <div className="badge badge-danger">{error}</div>}
      {message && (
        <div style={{ display: "flex", alignItems: "center", gap: 10, flexWrap: "wrap" }}>
          <div className="badge badge-success">{message}</div>
          {pendingLogout && (
            <button type="button" className="btn btn-secondary" onClick={() => void triggerImmediateLogout()}>
              Sign Out Now
            </button>
          )}
        </div>
      )}

      <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(min(320px, 100%), 1fr))", gap: 16 }}>
        <form className="card" style={{ padding: 18, display: "grid", gap: 10 }} onSubmit={handleSaveStore}>
          <div style={{ fontWeight: 700, display: "flex", alignItems: "center", gap: 8 }}>
            <StoreIcon size={17} /> Store Settings & Photo
          </div>
          <div style={{ display: "grid", gap: 4 }}>
            <label htmlFor="store-settings-name" style={{ fontSize: 12, fontWeight: 600 }}>
              Store Name
            </label>
            <input
              id="store-settings-name"
              className="input"
              placeholder="Store Name"
              minLength={2}
              maxLength={150}
              value={storeName}
              onChange={(e) => setStoreName(e.target.value)}
              disabled={storeSettingsDisabled}
              required
            />
          </div>
          <div style={{ display: "grid", gap: 4 }}>
            <label htmlFor="store-settings-category" style={{ fontSize: 12, fontWeight: 600 }}>
              Business Category
            </label>
            <input
              id="store-settings-category"
              className="input"
              placeholder="Business Category (e.g., Retail & Grocery)"
              maxLength={100}
              value={businessCategory}
              onChange={(e) => setBusinessCategory(e.target.value)}
              disabled={storeSettingsDisabled}
            />
          </div>
          <div style={{ display: "grid", gap: 4 }}>
            <label htmlFor="store-settings-address" style={{ fontSize: 12, fontWeight: 600 }}>
              Store Address
            </label>
            <input
              id="store-settings-address"
              className="input"
              placeholder="Store Address"
              maxLength={255}
              value={address}
              onChange={(e) => setAddress(e.target.value)}
              disabled={storeSettingsDisabled}
            />
          </div>
          <div style={{ display: "grid", gridTemplateColumns: "1fr 120px", gap: 8 }}>
            <div style={{ display: "grid", gap: 4 }}>
              <label htmlFor="store-settings-phone" style={{ fontSize: 12, fontWeight: 600 }}>
                Store Phone
              </label>
              <input
                id="store-settings-phone"
                className="input"
                placeholder="Store Phone"
                maxLength={30}
                value={storePhone}
                onChange={(e) => setStorePhone(e.target.value)}
                disabled={storeSettingsDisabled}
              />
            </div>
            <div style={{ display: "grid", gap: 4 }}>
              <label htmlFor="store-settings-tax-rate" style={{ fontSize: 12, fontWeight: 600 }}>
                Tax Rate (%)
              </label>
              <input
                id="store-settings-tax-rate"
                className="input"
                type="number"
                min={0}
                max={100}
                step="0.01"
                placeholder="Tax Rate (%)"
                aria-label="Default Tax Rate (%)"
                value={taxRate}
                onChange={(e) => setTaxRate(e.target.value)}
                disabled={storeSettingsDisabled}
              />
            </div>
          </div>
          <label style={{ display: "flex", alignItems: "center", gap: 8, fontSize: 13, cursor: storeSettingsDisabled ? "not-allowed" : "pointer" }}>
            <input
              type="checkbox"
              aria-label="Tax Inclusive Pricing"
              checked={isTaxInclusive}
              onChange={(e) => setIsTaxInclusive(e.target.checked)}
              disabled={storeSettingsDisabled}
            />
            Prices include tax (tax-inclusive)
          </label>
          <div style={{ fontSize: 12, color: "var(--text-muted)" }}>
            Default tax rate (%) is automatically applied to sales at POS checkout (can be overridden per cart).
          </div>
          <div style={{ display: "grid", gap: 4 }}>
            <label htmlFor="store-settings-photo-url" style={{ fontSize: 12, fontWeight: 600 }}>
              Store Photo URL
            </label>
            <input
              id="store-settings-photo-url"
              className="input"
              placeholder="Store Photo URL (https://... or data:image/...)"
              value={storePhotoUrl}
              onChange={(e) => setStorePhotoUrl(e.target.value)}
              disabled={storeSettingsDisabled}
            />
          </div>
          <div style={{ display: "grid", gap: 4 }}>
            <label htmlFor="store-settings-currency" style={{ fontSize: 12, fontWeight: 600 }}>
              Currency
            </label>
            <select
              id="store-settings-currency"
              className="select"
              value={currencyCode}
              onChange={(e) => setCurrencyCode(e.target.value)}
              disabled={storeSettingsDisabled}
            >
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
                aria-label={`Select theme color ${c}`}
                disabled={storeSettingsDisabled}
                onClick={() => setThemeColor(c)}
                style={{
                  width: 28,
                  height: 28,
                  borderRadius: "50%",
                  background: c,
                  border: themeColor === c ? "3px solid #18181b" : "2px solid #fff",
                  cursor: storeSettingsDisabled ? "not-allowed" : "pointer",
                  opacity: storeSettingsDisabled ? 0.6 : 1,
                }}
              />
            ))}
            <input
              type="color"
              aria-label="Custom theme color"
              disabled={storeSettingsDisabled}
              value={themeColor}
              onChange={(e) => setThemeColor(e.target.value)}
              style={{
                width: 36,
                height: 28,
                border: "none",
                background: "transparent",
                cursor: storeSettingsDisabled ? "not-allowed" : "pointer",
              }}
            />
          </div>

          <button className="btn btn-primary" type="submit" disabled={storeSettingsDisabled}>
            <Save size={15} /> {isSavingStore ? "Saving..." : isOwner ? "Save Store Settings" : "Owner Only"}
          </button>
        </form>

        <div style={{ display: "grid", gap: 16 }}>
          <form className="card" style={{ padding: 18, display: "grid", gap: 10 }} onSubmit={handleSaveProfile}>
            <div style={{ fontWeight: 700 }}>Owner / Staff Profile</div>
            <input className="input" placeholder="Full Name" value={fullName} onChange={(e) => setFullName(e.target.value)} required />
            <input className="input" placeholder="Phone Number" value={phone} onChange={(e) => setPhone(e.target.value)} />
            <button className="btn btn-secondary" type="submit" disabled={isSavingProfile || pendingLogout}>
              {isSavingProfile ? "Updating..." : "Update Profile"}
            </button>
          </form>

          <form className="card" style={{ padding: 18, display: "grid", gap: 10 }} onSubmit={handleSavePin}>
            <div style={{ fontWeight: 700, display: "flex", alignItems: "center", gap: 8 }}>
              <Lock size={16} /> Application Lock & PIN Security
            </div>
            <input
              className="input"
              type="password"
              placeholder="Current Password (required to update PIN)"
              aria-label="Current Password for PIN"
              value={pinCurrentPassword}
              onChange={(e) => setPinCurrentPassword(e.target.value)}
              required
            />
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
              <button className="btn btn-primary" type="submit" disabled={isSavingPin || pendingLogout}>
                {isSavingPin ? "Saving..." : "Save PIN Settings"}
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
            <button className="btn btn-secondary" type="submit" disabled={isChangingPassword || pendingLogout}>
              {isChangingPassword ? "Updating..." : "Update Password"}
            </button>
          </form>
        </div>
      </div>
    </div>
  );
}

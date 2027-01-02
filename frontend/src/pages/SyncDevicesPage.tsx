import { Bell, Laptop, Plus, RefreshCw, Smartphone, Wifi } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { apiFetch, hasPermission, NotificationPreferences, RegisteredDevice } from "../api/client";
import { useAuth } from "../context/AuthContext";

const DEFAULT_PREFS: NotificationPreferences = {
  transaction_alerts: true,
  stock_alerts: true,
  in_app_enabled: true,
  email_enabled: false,
  sound_enabled: true,
};

export function SyncDevicesPage() {
  const { activeStore, isOnline } = useAuth();
  const [devices, setDevices] = useState<RegisteredDevice[]>([]);
  const [prefs, setPrefs] = useState<NotificationPreferences>(DEFAULT_PREFS);
  const [deviceName, setDeviceName] = useState("");
  const [deviceType, setDeviceType] = useState<"desktop" | "tablet" | "mobile" | "pos_terminal">("pos_terminal");
  const [isLoading, setIsLoading] = useState(false);
  const [isRegistering, setIsRegistering] = useState(false);
  const [checkingInId, setCheckingInId] = useState<string | null>(null);
  const [prefsLoaded, setPrefsLoaded] = useState(false);
  const [isSavingPrefs, setIsSavingPrefs] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const storeId = activeStore?.store_id;
  const loadSeqRef = useRef(0);
  const activeStoreIdRef = useRef(storeId);
  activeStoreIdRef.current = storeId;

  useEffect(() => {
    loadSeqRef.current += 1;
    setDevices([]);
    setPrefs(DEFAULT_PREFS);
    setDeviceName("");
    setDeviceType("pos_terminal");
    setIsLoading(false);
    setIsRegistering(false);
    setCheckingInId(null);
    setPrefsLoaded(false);
    setIsSavingPrefs(false);
    setMessage(null);
    setError(null);
  }, [storeId]);

  const loadAll = useCallback(async () => {
    if (!storeId) return;
    const seq = ++loadSeqRef.current;
    setError(null);
    setIsLoading(true);
    try {
      const [devs, np] = await Promise.all([
        apiFetch<RegisteredDevice[]>(`/stores/${storeId}/devices`),
        apiFetch<NotificationPreferences>(`/stores/${storeId}/notifications/preferences`),
      ]);
      if (seq !== loadSeqRef.current) return;
      setDevices(devs);
      setPrefs(np);
      setPrefsLoaded(true);
    } catch (e) {
      if (seq !== loadSeqRef.current) return;
      setError((e as Error).message);
    } finally {
      if (seq === loadSeqRef.current) {
        setIsLoading(false);
      }
    }
  }, [storeId]);

  useEffect(() => {
    void loadAll();
  }, [loadAll]);

  if (!activeStore) return null;

  const canManageDevices = hasPermission(activeStore, "devices:manage");

  const handleAddDevice = async (e: React.FormEvent) => {
    e.preventDefault();
    if (isRegistering) return;
    const cleanedName = deviceName.trim();
    if (cleanedName.length < 2) {
      setMessage(null);
      setError("Device name must be at least 2 characters.");
      return;
    }
    setError(null);
    setMessage(null);
    setIsRegistering(true);
    const targetStoreId = activeStore.store_id;
    try {
      await apiFetch(`/stores/${targetStoreId}/devices`, {
        method: "POST",
        body: JSON.stringify({ device_name: cleanedName, device_type: deviceType, sync_mode: "cloud" }),
      });
      if (activeStoreIdRef.current !== targetStoreId) return;
      setDeviceName("");
      setMessage("Device registered.");
      await loadAll();
    } catch (err) {
      if (activeStoreIdRef.current !== targetStoreId) return;
      setError((err as Error).message);
    } finally {
      if (activeStoreIdRef.current === targetStoreId) {
        setIsRegistering(false);
      }
    }
  };

  const handleCheckIn = async (deviceId: string) => {
    if (checkingInId !== null) return;
    setError(null);
    setMessage(null);
    setCheckingInId(deviceId);
    const targetStoreId = activeStore.store_id;
    try {
      await apiFetch(`/stores/${targetStoreId}/devices/${deviceId}/sync?sync_mode=cloud`, { method: "POST" });
      if (activeStoreIdRef.current !== targetStoreId) return;
      setMessage("Device check-in recorded.");
      await loadAll();
    } catch (err) {
      if (activeStoreIdRef.current !== targetStoreId) return;
      setError((err as Error).message);
    } finally {
      if (activeStoreIdRef.current === targetStoreId) {
        setCheckingInId(null);
      }
    }
  };

  const handleSavePrefs = async () => {
    if (isSavingPrefs || !prefsLoaded) return;
    setError(null);
    setMessage(null);
    setIsSavingPrefs(true);
    const targetStoreId = activeStore.store_id;
    try {
      await apiFetch(`/stores/${targetStoreId}/notifications/preferences`, {
        method: "PUT",
        body: JSON.stringify(prefs),
      });
      if (activeStoreIdRef.current !== targetStoreId) return;
      window.dispatchEvent(new CustomEvent("pasaley:notifications-refresh"));
      setMessage("Notification channel settings saved.");
    } catch (err) {
      if (activeStoreIdRef.current !== targetStoreId) return;
      setError((err as Error).message);
    } finally {
      if (activeStoreIdRef.current === targetStoreId) {
        setIsSavingPrefs(false);
      }
    }
  };

  return (
    <div style={{ display: "grid", gap: 18 }}>
      <div>
        <h2 style={{ margin: 0 }}>Cloud Devices & Notification Channels</h2>
        <div style={{ fontSize: 13, color: "var(--text-muted)" }}>
          Cloud connection status, registered store devices, and in-app alert preferences.
        </div>
      </div>

      {error && <div className="badge badge-danger">{error}</div>}
      {message && <div className="badge badge-success">{message}</div>}

      <div className="card" style={{ padding: 18, display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 12 }}>
        <div>
          <div style={{ fontWeight: 700, display: "flex", alignItems: "center", gap: 8 }}>
            <Wifi size={18} color={isOnline ? "var(--success)" : "var(--danger)"} />
            Cloud Connection Status: {isOnline ? "Online (Cloud Connected)" : "Offline (Connection Required)"}
          </div>
          <div style={{ fontSize: 12, color: "var(--text-muted)", marginTop: 4 }}>
            Pasaley is cloud-connected. An active internet connection is required to finalize POS checkouts, update inventory, and sync data across devices (draft carts remain saved in your browser while you reconnect).
          </div>
        </div>
        <span className={`badge ${isOnline ? "badge-success" : "badge-danger"}`}>
          {isOnline ? "Connected" : "Offline"}
        </span>
      </div>

      <div className="card" style={{ padding: 18 }}>
        <h3 style={{ marginTop: 0 }}>Device Management</h3>
        {canManageDevices ? (
          <form style={{ display: "flex", gap: 10, flexWrap: "wrap", marginBottom: 16 }} onSubmit={handleAddDevice}>
            <input
              className="input"
              style={{ flex: "1 1 200px" }}
              placeholder="Device Name (e.g., Counter Terminal 1)"
              maxLength={120}
              value={deviceName}
              onChange={(e) => setDeviceName(e.target.value)}
              required
            />
            <select className="select" style={{ width: 150 }} value={deviceType} onChange={(e) => setDeviceType(e.target.value as typeof deviceType)}>
              <option value="pos_terminal">POS Terminal</option>
              <option value="desktop">Desktop</option>
              <option value="tablet">Tablet</option>
              <option value="mobile">Mobile</option>
            </select>
            <button
              className="btn btn-primary"
              type="submit"
              disabled={isRegistering || deviceName.trim().length === 0}
            >
              <Plus size={15} /> {isRegistering ? "Registering..." : "Register Device"}
            </button>
          </form>
        ) : (
          <div style={{ fontSize: 13, color: "var(--text-muted)", marginBottom: 12 }}>
            Only store owners can register or check in devices.
          </div>
        )}

        {isLoading && devices.length === 0 ? (
          <div style={{ fontSize: 13, color: "var(--text-muted)" }}>Loading devices...</div>
        ) : devices.length === 0 ? (
          <div style={{ fontSize: 13, color: "var(--text-muted)" }}>No devices registered yet.</div>
        ) : (
          devices.map((d) => (
            <div
              key={d.id}
              style={{
                display: "flex",
                justifyContent: "space-between",
                alignItems: "center",
                padding: "10px 0",
                borderBottom: "1px solid var(--border)",
                flexWrap: "wrap",
                gap: 8,
              }}
            >
              <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
                {d.device_type === "mobile" || d.device_type === "tablet" ? <Smartphone size={18} /> : <Laptop size={18} />}
                <div>
                  <div style={{ fontWeight: 700 }}>{d.device_name}</div>
                  <div style={{ fontSize: 12, color: "var(--text-muted)" }}>
                    {d.device_type.replace("_", " ")} · Cloud-connected · Last check-in: {new Date(d.last_synced_at).toLocaleString()}
                  </div>
                </div>
              </div>
              {canManageDevices && (
                <div style={{ display: "flex", gap: 6 }}>
                  <button
                    className="btn btn-primary"
                    style={{ fontSize: 12, padding: "6px 10px" }}
                    disabled={checkingInId !== null}
                    onClick={() => handleCheckIn(d.id)}
                  >
                    <RefreshCw size={13} /> {checkingInId === d.id ? "Checking in..." : "Check In"}
                  </button>
                </div>
              )}
            </div>
          ))
        )}
      </div>

      <div className="card" style={{ padding: 18 }}>
        <h3 style={{ marginTop: 0, marginBottom: 6, display: "flex", alignItems: "center", gap: 8 }}>
          <Bell size={18} /> Notification Channel Settings
        </h3>
        <div style={{ fontSize: 12, color: "var(--text-muted)", marginBottom: 12 }}>
          Transaction, stock, and in-app toggles control live alerts in the notification bell.
        </div>
        {isLoading && !prefsLoaded && (
          <div style={{ fontSize: 12, color: "var(--text-muted)", marginBottom: 10 }}>
            Loading notification preferences...
          </div>
        )}
        <div style={{ display: "grid", gap: 10, maxWidth: 460 }}>
          {(
            [
              ["transaction_alerts", "Transaction Notifications (sales, returns, voids)", false],
              ["stock_alerts", "Stock Notifications (low stock & out-of-stock alerts)", false],
              ["in_app_enabled", "In-App Notification Bell", false],
              ["sound_enabled", "POS Sound Alerts (chime on completed sales & new alerts)", false],
              ["email_enabled", "Email Digest Notifications (Coming soon)", true],
            ] as const
          ).map(([key, label, isDisabled]) => {
            const checkboxDisabled = isDisabled || !prefsLoaded || isSavingPrefs;
            return (
              <label
                key={key}
                style={{
                  display: "flex",
                  alignItems: "center",
                  gap: 10,
                  fontSize: 14,
                  cursor: checkboxDisabled ? "not-allowed" : "pointer",
                  opacity: checkboxDisabled ? 0.6 : 1,
                }}
              >
                <input
                  type="checkbox"
                  checked={prefs[key]}
                  disabled={checkboxDisabled}
                  onChange={(e) => setPrefs((p) => ({ ...p, [key]: e.target.checked }))}
                />
                {label}
              </label>
            );
          })}
          <button
            className="btn btn-primary"
            style={{ width: "fit-content", marginTop: 6 }}
            disabled={isSavingPrefs || !prefsLoaded}
            onClick={handleSavePrefs}
          >
            {isSavingPrefs ? "Saving..." : "Save Channel Settings"}
          </button>
        </div>
      </div>
    </div>
  );
}

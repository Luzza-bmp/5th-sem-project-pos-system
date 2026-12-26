import { Bell, Laptop, Plus, RefreshCw, Smartphone, Wifi } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { apiFetch, hasPermission, NotificationPreferences, RegisteredDevice } from "../api/client";
import { useAuth } from "../context/AuthContext";

export function SyncDevicesPage() {
  const { activeStore, isOnline } = useAuth();
  const [devices, setDevices] = useState<RegisteredDevice[]>([]);
  const [prefs, setPrefs] = useState<NotificationPreferences>({
    transaction_alerts: true,
    stock_alerts: true,
    in_app_enabled: true,
    email_enabled: false,
    sound_enabled: true,
  });
  const [deviceName, setDeviceName] = useState("");
  const [deviceType, setDeviceType] = useState<"desktop" | "tablet" | "mobile" | "pos_terminal">("pos_terminal");
  const [syncMode, setSyncMode] = useState<"cloud" | "lan" | "offline">("cloud");
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const storeId = activeStore?.store_id;

  const loadAll = useCallback(async () => {
    if (!storeId) return;
    try {
      const [devs, np] = await Promise.all([
        apiFetch<RegisteredDevice[]>(`/stores/${storeId}/devices`),
        apiFetch<NotificationPreferences>(`/stores/${storeId}/notifications/preferences`),
      ]);
      setDevices(devs);
      setPrefs(np);
    } catch (e) {
      setError((e as Error).message);
    }
  }, [storeId]);

  useEffect(() => {
    void loadAll();
  }, [loadAll]);

  if (!activeStore) return null;

  const canManageDevices = hasPermission(activeStore, "devices:manage");

  const handleAddDevice = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    try {
      await apiFetch(`/stores/${activeStore.store_id}/devices`, {
        method: "POST",
        body: JSON.stringify({ device_name: deviceName, device_type: deviceType, sync_mode: syncMode }),
      });
      setDeviceName("");
      await loadAll();
    } catch (err) {
      setError((err as Error).message);
    }
  };

  const handleSync = async (deviceId: string, mode?: "cloud" | "lan" | "offline") => {
    setError(null);
    setMessage(null);
    try {
      const qs = mode ? `?sync_mode=${mode}` : "";
      await apiFetch(`/stores/${activeStore.store_id}/devices/${deviceId}/sync${qs}`, { method: "POST" });
      setMessage(`Device synced${mode ? ` via ${mode.toUpperCase()}` : ""}.`);
      await loadAll();
    } catch (err) {
      setError((err as Error).message);
    }
  };

  const handleSavePrefs = async () => {
    setError(null);
    setMessage(null);
    try {
      await apiFetch(`/stores/${activeStore.store_id}/notifications/preferences`, {
        method: "PUT",
        body: JSON.stringify(prefs),
      });
      setMessage("Notification channel settings saved.");
    } catch (err) {
      setError((err as Error).message);
    }
  };

  return (
    <div style={{ display: "grid", gap: 18 }}>
      <div>
        <h2 style={{ margin: 0 }}>Sync, Devices & Notification Channels</h2>
        <div style={{ fontSize: 13, color: "var(--text-muted)" }}>
          Offline-first local operation status, Cloud/LAN sync modes, registered devices, and alert channels.
        </div>
      </div>

      {error && <div className="badge badge-danger">{error}</div>}
      {message && <div className="badge badge-success">{message}</div>}

      <div className="card" style={{ padding: 18, display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 12 }}>
        <div>
          <div style={{ fontWeight: 700, display: "flex", alignItems: "center", gap: 8 }}>
            <Wifi size={18} color={isOnline ? "var(--success)" : "var(--danger)"} />
            Local Operation Mode: {isOnline ? "Online (Cloud & LAN Ready)" : "Offline-First Local Mode"}
          </div>
          <div style={{ fontSize: 12, color: "var(--text-muted)", marginTop: 4 }}>
            Draft carts and preferences are cached locally in your browser so POS keeps working even if connectivity drops.
          </div>
        </div>
        <span className={`badge ${isOnline ? "badge-success" : "badge-warning"}`}>
          {isOnline ? "Connected" : "Local Cache Active"}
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
            <select className="select" style={{ width: 140 }} value={syncMode} onChange={(e) => setSyncMode(e.target.value as typeof syncMode)}>
              <option value="cloud">Cloud Sync</option>
              <option value="lan">LAN Sync</option>
              <option value="offline">Offline Local</option>
            </select>
            <button className="btn btn-primary" type="submit">
              <Plus size={15} /> Register Device
            </button>
          </form>
        ) : (
          <div style={{ fontSize: 13, color: "var(--text-muted)", marginBottom: 12 }}>
            Only store owners can register or sync devices.
          </div>
        )}

        {devices.length === 0 ? (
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
                    {d.device_type} · Mode: {d.sync_mode.toUpperCase()} · Last sync: {new Date(d.last_synced_at).toLocaleString()}
                  </div>
                </div>
              </div>
              {canManageDevices && (
                <div style={{ display: "flex", gap: 6 }}>
                  <button className="btn btn-secondary" style={{ fontSize: 12, padding: "6px 10px" }} onClick={() => handleSync(d.id, "cloud")}>
                    Cloud Sync
                  </button>
                  <button className="btn btn-secondary" style={{ fontSize: 12, padding: "6px 10px" }} onClick={() => handleSync(d.id, "lan")}>
                    LAN Sync
                  </button>
                  <button className="btn btn-primary" style={{ fontSize: 12, padding: "6px 10px" }} onClick={() => handleSync(d.id)}>
                    <RefreshCw size={13} /> Sync Now
                  </button>
                </div>
              )}
            </div>
          ))
        )}
      </div>

      <div className="card" style={{ padding: 18 }}>
        <h3 style={{ marginTop: 0, display: "flex", alignItems: "center", gap: 8 }}>
          <Bell size={18} /> Notification Channel Settings
        </h3>
        <div style={{ display: "grid", gap: 10, maxWidth: 420 }}>
          {(
            [
              ["transaction_alerts", "Transaction Notifications (sales, returns, voids)"],
              ["stock_alerts", "Stock Notifications (low stock & out-of-stock alerts)"],
              ["in_app_enabled", "In-App Notification Bell"],
              ["email_enabled", "Email Digest Notifications"],
              ["sound_enabled", "POS Sound Alerts"],
            ] as const
          ).map(([key, label]) => (
            <label key={key} style={{ display: "flex", alignItems: "center", gap: 10, fontSize: 14, cursor: "pointer" }}>
              <input
                type="checkbox"
                checked={prefs[key]}
                onChange={(e) => setPrefs((p) => ({ ...p, [key]: e.target.checked }))}
              />
              {label}
            </label>
          ))}
          <button className="btn btn-primary" style={{ width: "fit-content", marginTop: 6 }} onClick={handleSavePrefs}>
            Save Channel Settings
          </button>
        </div>
      </div>
    </div>
  );
}

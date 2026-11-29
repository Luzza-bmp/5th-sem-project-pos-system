import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Store as StoreIcon, UserPlus } from "lucide-react";
import { useState } from "react";
import { apiFetch, StoreMember } from "../api/client";
import { useAuth } from "../context/AuthContext";

export function StaffSettingsPage() {
  const { activeStore, refreshSession } = useAuth();
  const queryClient = useQueryClient();
  const storeId = activeStore?.store_id ?? "";
  const isOwner = activeStore?.role === "owner";

  const [inviteEmail, setInviteEmail] = useState("");
  const [inviteRole, setInviteRole] = useState<"cashier" | "manager">("cashier");
  const [createdToken, setCreatedToken] = useState<string | null>(null);
  const [newStoreName, setNewStoreName] = useState("");
  const [acceptToken, setAcceptToken] = useState("");
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const { data: members = [] } = useQuery({
    queryKey: ["members", storeId],
    queryFn: () => apiFetch<StoreMember[]>(`/stores/${storeId}/members`),
    enabled: Boolean(storeId),
  });

  const inviteMutation = useMutation({
    mutationFn: () =>
      apiFetch<{ invite_token: string }>(`/stores/${storeId}/invites`, {
        method: "POST",
        body: JSON.stringify({ email: inviteEmail, role: inviteRole }),
      }),
    onSuccess: (data) => {
      setErrorMsg(null);
      setCreatedToken(data.invite_token);
      setInviteEmail("");
    },
    onError: (e: Error) => setErrorMsg(e.message),
  });

  const toggleMemberMutation = useMutation({
    mutationFn: (m: StoreMember) =>
      apiFetch(`/stores/${storeId}/members/${m.id}`, {
        method: "PATCH",
        body: JSON.stringify({ role: m.role, is_active: !m.is_active }),
      }),
    onSuccess: () => void queryClient.invalidateQueries({ queryKey: ["members", storeId] }),
    onError: (e: Error) => setErrorMsg(e.message),
  });

  const createStoreMutation = useMutation({
    mutationFn: () =>
      apiFetch("/stores", {
        method: "POST",
        body: JSON.stringify({ name: newStoreName, theme_color: "#1E88E5", currency_code: "NPR" }),
      }),
    onSuccess: async () => {
      setNewStoreName("");
      await refreshSession();
    },
    onError: (e: Error) => setErrorMsg(e.message),
  });

  const acceptInviteMutation = useMutation({
    mutationFn: () =>
      apiFetch("/stores/invites/accept", {
        method: "POST",
        body: JSON.stringify({ token: acceptToken.trim() }),
      }),
    onSuccess: async () => {
      setAcceptToken("");
      await refreshSession();
    },
    onError: (e: Error) => setErrorMsg(e.message),
  });

  return (
    <div style={{ display: "grid", gap: 20 }}>
      {errorMsg && (
        <div className="badge badge-danger" style={{ padding: "10px 14px", borderRadius: 10 }}>
          {errorMsg}
        </div>
      )}

      <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(320px, 1fr))", gap: 16 }}>
        <div className="card">
          <h3 style={{ margin: "0 0 10px", display: "flex", alignItems: "center", gap: 8 }}>
            <StoreIcon size={18} /> Open Another Store (Multi-Tenant Demo)
          </h3>
          <p style={{ fontSize: 13, color: "var(--text-muted)", margin: "0 0 12px" }}>
            Create a second isolated store and switch between them in the top bar.
          </p>
          <div style={{ display: "flex", gap: 8 }}>
            <input
              className="input"
              placeholder="Second store name..."
              value={newStoreName}
              onChange={(e) => setNewStoreName(e.target.value)}
            />
            <button
              className="btn btn-primary"
              disabled={!newStoreName.trim() || createStoreMutation.isPending}
              onClick={() => createStoreMutation.mutate()}
            >
              Create
            </button>
          </div>
        </div>

        <div className="card">
          <h3 style={{ margin: "0 0 10px" }}>Join Another Store via Invite Token</h3>
          <p style={{ fontSize: 13, color: "var(--text-muted)", margin: "0 0 12px" }}>
            Accept an invitation issued to your email address.
          </p>
          <div style={{ display: "flex", gap: 8 }}>
            <input
              className="input"
              placeholder="Paste invite token..."
              value={acceptToken}
              onChange={(e) => setAcceptToken(e.target.value)}
            />
            <button
              className="btn btn-secondary"
              disabled={!acceptToken.trim() || acceptInviteMutation.isPending}
              onClick={() => acceptInviteMutation.mutate()}
            >
              Accept
            </button>
          </div>
        </div>
      </div>

      {isOwner && (
        <div className="card">
          <h3 style={{ margin: "0 0 12px", display: "flex", alignItems: "center", gap: 8 }}>
            <UserPlus size={18} /> Invite Staff to {activeStore?.store_name}
          </h3>
          <div style={{ display: "flex", gap: 10, flexWrap: "wrap" }}>
            <input
              className="input"
              style={{ flex: 1, minWidth: 220 }}
              type="email"
              placeholder="staff@email.com"
              value={inviteEmail}
              onChange={(e) => setInviteEmail(e.target.value)}
            />
            <select
              className="select"
              style={{ width: 150 }}
              value={inviteRole}
              onChange={(e) => setInviteRole(e.target.value as "cashier" | "manager")}
            >
              <option value="cashier">Cashier</option>
              <option value="manager">Manager</option>
            </select>
            <button
              className="btn btn-primary"
              disabled={!inviteEmail.trim() || inviteMutation.isPending}
              onClick={() => inviteMutation.mutate()}
            >
              Generate Invite Token
            </button>
          </div>
          {createdToken && (
            <div style={{ marginTop: 12, padding: 12, background: "var(--primary-soft)", borderRadius: 10, fontSize: 13 }}>
              <strong>Invite Token (share with staff):</strong>{" "}
              <code style={{ userSelect: "all" }}>{createdToken}</code>
            </div>
          )}
        </div>
      )}

      <div className="card" style={{ overflowX: "auto" }}>
        <h3 style={{ margin: "0 0 12px" }}>Store Members</h3>
        <table className="table">
          <thead>
            <tr>
              <th>Name</th>
              <th>Email</th>
              <th>Role</th>
              <th>Status</th>
              {isOwner && <th>Action</th>}
            </tr>
          </thead>
          <tbody>
            {members.map((m) => (
              <tr key={m.id}>
                <td style={{ fontWeight: 600 }}>{m.full_name}</td>
                <td>{m.email}</td>
                <td>
                  <span className="badge badge-info">{m.role}</span>
                </td>
                <td>
                  <span className={`badge ${m.is_active ? "badge-success" : "badge-danger"}`}>
                    {m.is_active ? "Active" : "Disabled"}
                  </span>
                </td>
                {isOwner && (
                  <td>
                    {m.role !== "owner" && (
                      <button
                        className="btn btn-secondary"
                        style={{ padding: "5px 10px", fontSize: 12 }}
                        onClick={() => toggleMemberMutation.mutate(m)}
                      >
                        {m.is_active ? "Deactivate" : "Reactivate"}
                      </button>
                    )}
                  </td>
                )}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

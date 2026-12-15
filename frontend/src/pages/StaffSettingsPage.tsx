import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Shield, Store as StoreIcon, UserPlus } from "lucide-react";
import { useState } from "react";
import { apiFetch, StoreMember } from "../api/client";
import { useAuth } from "../context/AuthContext";

const ALL_PERMISSIONS = [
  "product:read",
  "product:write",
  "pos:checkout",
  "orders:manage",
  "payment:verify",
  "reports:read",
  "parties:read",
  "parties:write",
  "accounting:read",
  "accounting:write",
  "ai:propose",
  "ai:approve",
  "audit:read",
];

const ROLE_DEFAULT_PERMISSIONS: Record<StoreMember["role"], string[]> = {
  cashier: ["product:read", "pos:checkout", "payment:verify", "reports:read", "parties:read"],
  manager: [
    "product:read",
    "product:write",
    "pos:checkout",
    "orders:manage",
    "payment:verify",
    "ai:propose",
    "ai:approve",
    "reports:read",
    "parties:read",
    "parties:write",
    "accounting:read",
    "accounting:write",
    "audit:read",
  ],
  owner: [
    "store:manage",
    "staff:invite",
    "staff:manage",
    "product:read",
    "product:write",
    "pos:checkout",
    "orders:manage",
    "payment:verify",
    "ai:propose",
    "ai:approve",
    "reports:read",
    "parties:read",
    "parties:write",
    "accounting:read",
    "accounting:write",
    "audit:read",
    "devices:manage",
  ],
};

export function StaffSettingsPage() {
  const { user, activeStore, refreshSession } = useAuth();
  const queryClient = useQueryClient();
  const storeId = activeStore?.store_id ?? "";
  const isOwner = activeStore?.role === "owner";

  const [inviteEmail, setInviteEmail] = useState("");
  const [inviteRole, setInviteRole] = useState<"cashier" | "manager">("cashier");
  const [createdToken, setCreatedToken] = useState<string | null>(null);
  const [newStoreName, setNewStoreName] = useState("");
  const [acceptToken, setAcceptToken] = useState("");
  const [editingMember, setEditingMember] = useState<StoreMember | null>(null);
  const [editRole, setEditRole] = useState<StoreMember["role"]>("cashier");
  const [salaryAmount, setSalaryAmount] = useState("0");
  const [salaryCycle, setSalaryCycle] = useState<"monthly" | "weekly" | "daily">("monthly");
  const [customPerms, setCustomPerms] = useState<string[]>([]);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const { data: members = [] } = useQuery({
    queryKey: ["members", storeId],
    queryFn: () => apiFetch<StoreMember[]>(`/stores/${storeId}/members`),
    enabled: Boolean(storeId),
  });

  const activeOwnerCount = members.filter((m) => m.role === "owner" && m.is_active).length;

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

  const saveMemberDetails = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!editingMember) return;
    setErrorMsg(null);
    const editedSelf = user?.id === editingMember.user_id;
    try {
      await apiFetch(`/stores/${storeId}/members/${editingMember.id}`, {
        method: "PATCH",
        body: JSON.stringify({
          role: editRole,
          is_active: editingMember.is_active,
          salary_amount: Number(salaryAmount) || 0,
          salary_cycle: salaryCycle,
          custom_permissions: customPerms.filter(
            (p) => !ROLE_DEFAULT_PERMISSIONS[editRole].includes(p)
          ),
        }),
      });
      setEditingMember(null);
      await queryClient.invalidateQueries({ queryKey: ["members", storeId] });
      if (editedSelf) {
        await refreshSession();
      }
    } catch (err) {
      setErrorMsg((err as Error).message);
    }
  };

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

      <section className="card" style={{ padding: 20 }}>
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 14 }}>
          <div>
            <h2 style={{ margin: 0, fontSize: 18 }}>Staff, Salaries & Role Permissions</h2>
            <div style={{ fontSize: 13, color: "var(--text-muted)" }}>
              Manage staff profiles, salary attribution, and permission-gated access.
            </div>
          </div>
          <span className="badge badge-info">Role: {activeStore?.role.toUpperCase()}</span>
        </div>

        <table className="table">
          <thead>
            <tr>
              <th>Staff Member</th>
              <th>Role</th>
              <th>Salary</th>
              <th>Permissions</th>
              <th>Status</th>
              {isOwner && <th>Action</th>}
            </tr>
          </thead>
          <tbody>
            {members.map((m) => (
              <tr key={m.id}>
                <td>
                  <div style={{ fontWeight: 600 }}>{m.full_name}</div>
                  <div style={{ fontSize: 12, color: "var(--text-muted)" }}>{m.email}</div>
                </td>
                <td>
                  <span className="badge badge-neutral">{m.role}</span>
                </td>
                <td style={{ fontWeight: 600 }}>
                  {activeStore?.currency_code} {Number(m.salary_amount || 0).toFixed(2)} / {m.salary_cycle || "monthly"}
                </td>
                <td style={{ fontSize: 12, color: "var(--text-muted)" }}>
                  {m.permissions?.length ?? 0} granted
                </td>
                <td>
                  <span className={`badge ${m.is_active ? "badge-success" : "badge-danger"}`}>
                    {m.is_active ? "Active" : "Disabled"}
                  </span>
                </td>
                {isOwner && (
                  <td>
                    <div style={{ display: "flex", gap: 6 }}>
                      <button
                        className="btn btn-secondary"
                        style={{ padding: "5px 10px", fontSize: 12 }}
                        onClick={() => {
                          setEditingMember(m);
                          setEditRole(m.role);
                          setSalaryAmount(String(m.salary_amount || 0));
                          setSalaryCycle((m.salary_cycle as "monthly" | "weekly" | "daily") || "monthly");
                          setCustomPerms(
                            m.custom_permissions ??
                              (m.permissions || []).filter(
                                (p) => !ROLE_DEFAULT_PERMISSIONS[m.role].includes(p)
                              )
                          );
                        }}
                      >
                        <Shield size={12} /> Edit Staff
                      </button>
                      {m.role !== "owner" && (
                        <button
                          className="btn btn-secondary"
                          style={{ padding: "5px 10px", fontSize: 12 }}
                          onClick={() => toggleMemberMutation.mutate(m)}
                        >
                          {m.is_active ? "Disable" : "Enable"}
                        </button>
                      )}
                    </div>
                  </td>
                )}
              </tr>
            ))}
          </tbody>
        </table>
      </section>

      {isOwner && (
        <section className="card" style={{ padding: 20 }}>
          <h3 style={{ marginTop: 0, display: "flex", alignItems: "center", gap: 8 }}>
            <UserPlus size={17} /> Invite Staff Member
          </h3>
          <form
            onSubmit={(e) => {
              e.preventDefault();
              inviteMutation.mutate();
            }}
            style={{ display: "flex", gap: 10, flexWrap: "wrap" }}
          >
            <input
              className="input"
              style={{ flex: "1 1 220px" }}
              type="email"
              placeholder="Staff email address"
              value={inviteEmail}
              onChange={(e) => setInviteEmail(e.target.value)}
              required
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
            <button className="btn btn-primary" type="submit" disabled={inviteMutation.isPending}>
              Generate Invite Token
            </button>
          </form>

          {createdToken && (
            <div style={{ marginTop: 12, padding: 12, background: "var(--primary-soft)", borderRadius: 10, fontSize: 13 }}>
              <strong>Invite Token (share with staff):</strong> <code>{createdToken}</code>
            </div>
          )}
        </section>
      )}

      <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 16 }}>
        <section className="card" style={{ padding: 20 }}>
          <h3 style={{ marginTop: 0, display: "flex", alignItems: "center", gap: 8 }}>
            <StoreIcon size={17} /> Create Another Store Workspace
          </h3>
          <div style={{ display: "flex", gap: 8 }}>
            <input
              className="input"
              placeholder="New store name..."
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
        </section>

        <section className="card" style={{ padding: 20 }}>
          <h3 style={{ marginTop: 0 }}>Join Store via Invite Token</h3>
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
              Join
            </button>
          </div>
        </section>
      </div>

      {editingMember && (
        <div className="modal-backdrop">
          <form className="modal-card" onSubmit={saveMemberDetails}>
            <h3 style={{ marginTop: 0 }}>Edit {editingMember.full_name}</h3>
            <div style={{ display: "grid", gap: 10 }}>
              <div>
                <label
                  htmlFor="edit-member-role"
                  style={{ display: "block", fontSize: 13, fontWeight: 700, marginBottom: 4 }}
                >
                  Role
                </label>
                <select
                  id="edit-member-role"
                  className="select"
                  value={editRole}
                  disabled={editingMember.role === "owner" && activeOwnerCount <= 1}
                  onChange={(e) => {
                    const newRole = e.target.value as StoreMember["role"];
                    setEditRole(newRole);
                    setCustomPerms([]);
                  }}
                >
                  <option value="cashier">Cashier</option>
                  <option value="manager">Manager</option>
                  <option value="owner">Owner</option>
                </select>
                {editingMember.role === "owner" && activeOwnerCount <= 1 && (
                  <div style={{ fontSize: 12, color: "var(--text-muted)", marginTop: 4 }}>
                    At least one active owner is required.
                  </div>
                )}
              </div>
              <div style={{ display: "grid", gridTemplateColumns: "1fr 120px", gap: 8 }}>
                <input
                  className="input"
                  type="number"
                  step="0.01"
                  placeholder="Salary Amount"
                  value={salaryAmount}
                  onChange={(e) => setSalaryAmount(e.target.value)}
                />
                <select className="select" value={salaryCycle} onChange={(e) => setSalaryCycle(e.target.value as typeof salaryCycle)}>
                  <option value="monthly">Monthly</option>
                  <option value="weekly">Weekly</option>
                  <option value="daily">Daily</option>
                </select>
              </div>
              <div style={{ fontSize: 13, fontWeight: 700, marginTop: 4 }}>Granular Permissions</div>
              <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 6, maxHeight: 200, overflowY: "auto" }}>
                {ALL_PERMISSIONS.map((perm) => {
                  const isRoleDefault = ROLE_DEFAULT_PERMISSIONS[editRole].includes(perm);
                  return (
                    <label key={perm} style={{ display: "flex", alignItems: "center", gap: 6, fontSize: 12 }}>
                      <input
                        type="checkbox"
                        checked={isRoleDefault || customPerms.includes(perm)}
                        disabled={isRoleDefault}
                        onChange={(e) =>
                          setCustomPerms((prev) =>
                            e.target.checked ? [...prev, perm] : prev.filter((p) => p !== perm)
                          )
                        }
                      />
                      <span>{perm}</span>
                      {isRoleDefault && (
                        <span style={{ fontSize: 10, color: "var(--text-muted)" }}>(role)</span>
                      )}
                    </label>
                  );
                })}
              </div>
              <div style={{ display: "flex", justifyContent: "flex-end", gap: 8, marginTop: 8 }}>
                <button type="button" className="btn btn-secondary" onClick={() => setEditingMember(null)}>
                  Cancel
                </button>
                <button type="submit" className="btn btn-primary">
                  Save
                </button>
              </div>
            </div>
          </form>
        </div>
      )}
    </div>
  );
}

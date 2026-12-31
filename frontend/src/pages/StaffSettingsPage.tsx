import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ChevronDown, ChevronRight, Shield, Store as StoreIcon, UserPlus } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { apiFetch, StoreMember } from "../api/client";
import { useAuth } from "../context/AuthContext";

interface PermissionMeta {
  key: string;
  label: string;
  description: string;
}

interface PermissionGroup {
  title: string;
  permissions: PermissionMeta[];
}

const PERMISSION_GROUPS: PermissionGroup[] = [
  {
    title: "POS & Sales",
    permissions: [
      { key: "pos:checkout", label: "POS Checkout", description: "Ring up sales at the register" },
      { key: "orders:manage", label: "Manage Orders", description: "Cancel, refund, or edit orders" },
      { key: "payment:verify", label: "Verify Payments", description: "Confirm QR, bank, or digital payments" },
    ],
  },
  {
    title: "Inventory",
    permissions: [
      { key: "product:read", label: "View Products", description: "Browse inventory and prices" },
      { key: "product:write", label: "Manage Products", description: "Add, edit, or delete products" },
    ],
  },
  {
    title: "Customers & Suppliers",
    permissions: [
      { key: "parties:read", label: "View Customers & Suppliers", description: "View party list and balances" },
      { key: "parties:write", label: "Manage Customers & Suppliers", description: "Add or edit customers and suppliers" },
    ],
  },
  {
    title: "Finance & Reports",
    permissions: [
      { key: "reports:read", label: "View Reports", description: "Access sales and summary reports" },
      { key: "accounting:read", label: "View Accounting", description: "View ledger and expense records" },
      { key: "accounting:write", label: "Record Accounting", description: "Add expenses and ledger entries" },
      { key: "audit:read", label: "View Activity Log", description: "Inspect store audit history" },
    ],
  },
  {
    title: "AI Restock",
    permissions: [
      { key: "ai:propose", label: "Request AI Restock", description: "Generate AI restock suggestions" },
      { key: "ai:approve", label: "Approve AI Restock", description: "Approve and apply AI restock orders" },
    ],
  },
];

const ALL_CONFIGURABLE_PERMISSIONS = PERMISSION_GROUPS.flatMap((g) => g.permissions.map((p) => p.key));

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
  const canManageStaff = Boolean(isOwner || activeStore?.permissions?.includes("staff:manage"));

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
  const [showPermissions, setShowPermissions] = useState(false);
  const [togglingMemberId, setTogglingMemberId] = useState<string | null>(null);
  const [removingMemberId, setRemovingMemberId] = useState<string | null>(null);
  const [confirmDisableMember, setConfirmDisableMember] = useState<StoreMember | null>(null);
  const [confirmRemoveMember, setConfirmRemoveMember] = useState<StoreMember | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [editError, setEditError] = useState<string | null>(null);
  const [savingMember, setSavingMember] = useState(false);
  const activeStoreIdRef = useRef(storeId);
  activeStoreIdRef.current = storeId;

  useEffect(() => {
    setInviteEmail("");
    setInviteRole("cashier");
    setCreatedToken(null);
    setNewStoreName("");
    setAcceptToken("");
    setEditingMember(null);
    setEditRole("cashier");
    setSalaryAmount("0");
    setSalaryCycle("monthly");
    setCustomPerms([]);
    setShowPermissions(false);
    setTogglingMemberId(null);
    setRemovingMemberId(null);
    setConfirmDisableMember(null);
    setConfirmRemoveMember(null);
    setErrorMsg(null);
    setEditError(null);
    setSavingMember(false);
  }, [storeId]);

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
    onMutate: (m: StoreMember) => {
      setErrorMsg(null);
      setTogglingMemberId(m.id);
    },
    onSuccess: () => {
      setErrorMsg(null);
      setConfirmDisableMember(null);
      void queryClient.invalidateQueries({ queryKey: ["members", storeId] });
    },
    onError: (e: Error) => {
      setConfirmDisableMember(null);
      setErrorMsg(e.message);
    },
    onSettled: () => setTogglingMemberId(null),
  });

  const removeMemberMutation = useMutation({
    mutationFn: (m: StoreMember) =>
      apiFetch(`/stores/${storeId}/members/${m.id}`, {
        method: "DELETE",
      }),
    onMutate: (m: StoreMember) => {
      setErrorMsg(null);
      setRemovingMemberId(m.id);
    },
    onSuccess: () => {
      setErrorMsg(null);
      setConfirmRemoveMember(null);
      void queryClient.invalidateQueries({ queryKey: ["members", storeId] });
    },
    onError: (e: Error) => {
      setConfirmRemoveMember(null);
      setErrorMsg(e.message);
    },
    onSettled: () => setRemovingMemberId(null),
  });

  const saveMemberDetails = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!editingMember || savingMember) return;
    setEditError(null);
    setSavingMember(true);
    const editedSelf = user?.id === editingMember.user_id;
    const targetStoreId = storeId;
    try {
      await apiFetch(`/stores/${targetStoreId}/members/${editingMember.id}`, {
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
      await queryClient.invalidateQueries({ queryKey: ["members", targetStoreId] });
      if (editedSelf) {
        await refreshSession();
      }
      if (activeStoreIdRef.current !== targetStoreId) return;
      setEditingMember(null);
      setEditError(null);
      setShowPermissions(false);
    } catch (err) {
      if (activeStoreIdRef.current !== targetStoreId) return;
      setEditError((err as Error).message);
    } finally {
      if (activeStoreIdRef.current === targetStoreId) {
        setSavingMember(false);
      }
    }
  };

  const createStoreMutation = useMutation({
    mutationFn: () =>
      apiFetch("/stores", {
        method: "POST",
        body: JSON.stringify({ name: newStoreName, theme_color: "#1E88E5", currency_code: "NPR" }),
      }),
    onSuccess: async () => {
      setErrorMsg(null);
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
      setErrorMsg(null);
      setAcceptToken("");
      await refreshSession();
    },
    onError: (e: Error) => setErrorMsg(e.message),
  });

  return (
    <div style={{ display: "grid", gridTemplateColumns: "minmax(0, 1fr)", gap: 20 }}>
      {errorMsg && (
        <div className="badge badge-danger" style={{ padding: "10px 14px", borderRadius: 10 }}>
          {errorMsg}
        </div>
      )}

      <section className="card" style={{ padding: 20 }}>
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 10, marginBottom: 14 }}>
          <div>
            <h2 style={{ margin: 0, fontSize: 18 }}>Staff, Salaries & Role Permissions</h2>
            <div style={{ fontSize: 13, color: "var(--text-muted)" }}>
              Manage staff profiles, salary attribution, and permission-gated access.
            </div>
          </div>
          <span className="badge badge-info">Role: {activeStore?.role.toUpperCase()}</span>
        </div>

        <div className="table-wrap">
          <table className="table">
          <thead>
            <tr>
              <th>Staff Member</th>
              <th>Role</th>
              {canManageStaff && <th>Salary</th>}
              <th>Permissions</th>
              <th>Status</th>
              {isOwner && <th>Action</th>}
            </tr>
          </thead>
          <tbody>
            {members.map((m) => (
              <tr key={m.id} style={!m.is_active ? { opacity: 0.72 } : undefined}>
                <td>
                  <div style={{ fontWeight: 600 }}>{m.full_name}</div>
                  <div style={{ fontSize: 12, color: "var(--text-muted)" }}>{m.email}</div>
                </td>
                <td>
                  <span className="badge badge-neutral">{m.role}</span>
                </td>
                {canManageStaff && (
                  <td style={{ fontWeight: 600 }}>
                    {m.salary_amount != null
                      ? `${activeStore?.currency_code} ${Number(m.salary_amount).toFixed(2)} / ${m.salary_cycle || "monthly"}`
                      : "—"}
                  </td>
                )}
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
                          setEditError(null);
                          setEditRole(m.role);
                          setSalaryAmount(String(m.salary_amount || 0));
                          setSalaryCycle((m.salary_cycle as "monthly" | "weekly" | "daily") || "monthly");
                          setCustomPerms(
                            m.custom_permissions ??
                              (m.permissions || []).filter(
                                (p) => !ROLE_DEFAULT_PERMISSIONS[m.role].includes(p)
                              )
                          );
                          setShowPermissions(false);
                        }}
                      >
                        <Shield size={12} /> Edit Staff
                      </button>
                      {m.role !== "owner" && (
                        <>
                          <button
                            className="btn btn-secondary"
                            style={{ padding: "5px 10px", fontSize: 12 }}
                            disabled={togglingMemberId === m.id || removingMemberId === m.id}
                            onClick={() => {
                              if (m.is_active) {
                                setConfirmDisableMember(m);
                              } else {
                                toggleMemberMutation.mutate(m);
                              }
                            }}
                          >
                            {togglingMemberId === m.id
                              ? m.is_active
                                ? "Disabling..."
                                : "Enabling..."
                              : m.is_active
                                ? "Disable"
                                : "Enable"}
                          </button>
                          <button
                            className="btn btn-secondary"
                            style={{
                              padding: "5px 10px",
                              fontSize: 12,
                              color: "var(--danger, #dc2626)",
                            }}
                            disabled={togglingMemberId === m.id || removingMemberId === m.id}
                            onClick={() => setConfirmRemoveMember(m)}
                          >
                            {removingMemberId === m.id ? "Removing..." : "Remove"}
                          </button>
                        </>
                      )}
                    </div>
                  </td>
                )}
              </tr>
            ))}
          </tbody>
          </table>
        </div>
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
            <div style={{ marginTop: 12, padding: 12, background: "var(--primary-soft)", borderRadius: 10, fontSize: 13, overflowWrap: "anywhere" }}>
              <strong>Invite Token (share with staff):</strong> <code style={{ wordBreak: "break-all" }}>{createdToken}</code>
            </div>
          )}
        </section>
      )}

      <div className="grid-2">
        <section className="card" style={{ padding: 20 }}>
          <h3 style={{ marginTop: 0, display: "flex", alignItems: "center", gap: 8 }}>
            <StoreIcon size={17} /> Create Another Store Workspace
          </h3>
          <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
            <input
              className="input"
              style={{ flex: "1 1 180px", minWidth: 0 }}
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
          <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
            <input
              className="input"
              style={{ flex: "1 1 180px", minWidth: 0 }}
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

      {editingMember && (() => {
        const roleDefaults = ROLE_DEFAULT_PERMISSIONS[editRole];
        const hasAllConfigurable = ALL_CONFIGURABLE_PERMISSIONS.every((p) => roleDefaults.includes(p));
        const extraCount = customPerms.filter((p) => !roleDefaults.includes(p)).length;
        const roleLabel = editRole.charAt(0).toUpperCase() + editRole.slice(1);

        return (
          <div className="modal-backdrop">
            <form className="modal-card" style={{ maxWidth: 520 }} onSubmit={saveMemberDetails}>
              <h3 style={{ marginTop: 0 }}>Edit {editingMember.full_name}</h3>
              {editError && (
                <div className="badge badge-danger" style={{ padding: "8px 12px", borderRadius: 10, marginBottom: 10, width: "100%" }}>
                  {editError}
                </div>
              )}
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
                <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(min(120px, 100%), 1fr))", gap: 8 }}>
                  <input
                    className="input"
                    type="number"
                    min="0"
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

                {hasAllConfigurable ? (
                  <div
                    style={{
                      border: "1px solid var(--border)",
                      borderRadius: 10,
                      padding: "10px 12px",
                      marginTop: 4,
                    }}
                  >
                    <div style={{ fontSize: 13, fontWeight: 700 }}>Permissions</div>
                    <div style={{ fontSize: 12, color: "var(--text-muted)", marginTop: 2 }}>
                      {roleLabel}s already include all store permissions.
                    </div>
                  </div>
                ) : (
                  <div
                    style={{
                      border: "1px solid var(--border)",
                      borderRadius: 10,
                      marginTop: 4,
                      overflow: "hidden",
                    }}
                  >
                    <button
                      type="button"
                      aria-expanded={showPermissions}
                      onClick={() => setShowPermissions((v) => !v)}
                      style={{
                        width: "100%",
                        display: "flex",
                        alignItems: "center",
                        justifyContent: "space-between",
                        padding: "10px 12px",
                        background: "transparent",
                        border: "none",
                        cursor: "pointer",
                        textAlign: "left",
                        color: "inherit",
                      }}
                    >
                      <div>
                        <div style={{ fontSize: 13, fontWeight: 700 }}>Extra Permissions</div>
                        <div style={{ fontSize: 12, color: "var(--text-muted)", marginTop: 2 }}>
                          {extraCount > 0
                            ? `Standard ${roleLabel} permissions + ${extraCount} extra`
                            : `Standard ${roleLabel} permissions`}
                        </div>
                      </div>
                      {showPermissions ? <ChevronDown size={16} /> : <ChevronRight size={16} />}
                    </button>

                    {showPermissions && (
                      <div
                        style={{
                          borderTop: "1px solid var(--border)",
                          padding: "10px 12px",
                          maxHeight: 280,
                          overflowY: "auto",
                          display: "grid",
                          gap: 12,
                        }}
                      >
                        {PERMISSION_GROUPS.map((group) => (
                          <div key={group.title} style={{ display: "grid", gap: 6 }}>
                            <div
                              style={{
                                fontSize: 11,
                                fontWeight: 700,
                                textTransform: "uppercase",
                                letterSpacing: "0.05em",
                                color: "var(--text-muted)",
                              }}
                            >
                              {group.title}
                            </div>
                            {group.permissions.map((perm) => {
                              const isRoleDefault = roleDefaults.includes(perm.key);
                              return (
                                <label
                                  key={perm.key}
                                  style={{
                                    display: "flex",
                                    alignItems: "flex-start",
                                    gap: 8,
                                    fontSize: 12,
                                    cursor: isRoleDefault ? "default" : "pointer",
                                  }}
                                >
                                  <input
                                    type="checkbox"
                                    style={{ marginTop: 2 }}
                                    checked={isRoleDefault || customPerms.includes(perm.key)}
                                    disabled={isRoleDefault}
                                    onChange={(e) =>
                                      setCustomPerms((prev) =>
                                        e.target.checked
                                          ? [...prev, perm.key]
                                          : prev.filter((p) => p !== perm.key)
                                      )
                                    }
                                  />
                                  <div style={{ display: "grid", gap: 1 }}>
                                    <div style={{ display: "flex", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
                                      <span style={{ fontWeight: 600 }}>{perm.label}</span>
                                      {isRoleDefault && (
                                        <span
                                          className="badge badge-neutral"
                                          style={{ fontSize: 10, padding: "1px 6px" }}
                                        >
                                          Included in role
                                        </span>
                                      )}
                                    </div>
                                    <span style={{ fontSize: 11, color: "var(--text-muted)" }}>
                                      {perm.description}
                                    </span>
                                  </div>
                                </label>
                              );
                            })}
                          </div>
                        ))}
                      </div>
                    )}
                  </div>
                )}

                <div style={{ display: "flex", justifyContent: "flex-end", gap: 8, flexWrap: "wrap", marginTop: 8 }}>
                  <button
                    type="button"
                    className="btn btn-secondary"
                    disabled={savingMember}
                    onClick={() => {
                      setEditingMember(null);
                      setEditError(null);
                      setShowPermissions(false);
                    }}
                  >
                    Cancel
                  </button>
                  <button type="submit" className="btn btn-primary" disabled={savingMember}>
                    {savingMember ? "Saving..." : "Save"}
                  </button>
                </div>
              </div>
            </form>
          </div>
        );
      })()}

      {confirmDisableMember && (
        <div className="modal-backdrop">
          <div className="modal-card" style={{ maxWidth: 440 }}>
            <h3 style={{ marginTop: 0 }}>Disable Staff Member?</h3>
            <p style={{ fontSize: 14, color: "var(--text-muted)", marginBottom: 18 }}>
              <strong>{confirmDisableMember.full_name}</strong> ({confirmDisableMember.email}) will immediately lose
              access to this store. Their historical sales, audit logs, and salary records will remain intact, and you
              can re-enable them later.
            </p>
            <div style={{ display: "flex", justifyContent: "flex-end", gap: 8, flexWrap: "wrap" }}>
              <button
                type="button"
                className="btn btn-secondary"
                disabled={togglingMemberId === confirmDisableMember.id}
                onClick={() => setConfirmDisableMember(null)}
              >
                Cancel
              </button>
              <button
                type="button"
                className="btn btn-primary"
                disabled={togglingMemberId === confirmDisableMember.id}
                onClick={() => toggleMemberMutation.mutate(confirmDisableMember)}
              >
                {togglingMemberId === confirmDisableMember.id ? "Disabling..." : "Confirm Disable"}
              </button>
            </div>
          </div>
        </div>
      )}

      {confirmRemoveMember && (
        <div className="modal-backdrop">
          <div className="modal-card" style={{ maxWidth: 440 }}>
            <h3 style={{ marginTop: 0 }}>Permanently Remove Staff Member?</h3>
            <p style={{ fontSize: 14, color: "var(--text-muted)", marginBottom: 18 }}>
              Are you sure you want to permanently remove <strong>{confirmRemoveMember.full_name}</strong> (
              {confirmRemoveMember.email}) from this store? They will need a new invite to rejoin.
            </p>
            <div style={{ display: "flex", justifyContent: "flex-end", gap: 8, flexWrap: "wrap" }}>
              <button
                type="button"
                className="btn btn-secondary"
                disabled={removingMemberId === confirmRemoveMember.id}
                onClick={() => setConfirmRemoveMember(null)}
              >
                Cancel
              </button>
              <button
                type="button"
                className="btn btn-primary"
                style={{ background: "var(--danger, #dc2626)", borderColor: "var(--danger, #dc2626)" }}
                disabled={removingMemberId === confirmRemoveMember.id}
                onClick={() => removeMemberMutation.mutate(confirmRemoveMember)}
              >
                {removingMemberId === confirmRemoveMember.id ? "Removing..." : "Permanently Remove"}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

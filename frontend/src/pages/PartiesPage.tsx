import { useQueryClient } from "@tanstack/react-query";
import { Plus, Truck, UserCheck } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { useLocation, useSearchParams } from "react-router-dom";
import { apiFetch, hasPermission, Party, PartySummary } from "../api/client";
import { useAuth } from "../context/AuthContext";
import { useDebouncedValue } from "../utils/useDebouncedValue";

const PARTIES_PAGE_SIZE = 50;

export function PartiesPage() {
  const { activeStore } = useAuth();
  const queryClient = useQueryClient();
  const location = useLocation();
  const [searchParams] = useSearchParams();
  const urlTab = searchParams.get("tab");
  const urlSearch = searchParams.get("q") ?? "";
  const loadSeqRef = useRef(0);
  const [parties, setParties] = useState<Party[]>([]);
  const [summary, setSummary] = useState<PartySummary | null>(null);
  const [hasMore, setHasMore] = useState(false);
  const [isLoadingMore, setIsLoadingMore] = useState(false);
  const [tab, setTab] = useState<"supplier" | "customer">(urlTab === "customer" ? "customer" : "supplier");
  const [searchQuery, setSearchQuery] = useState(urlSearch);
  const debouncedSearch = useDebouncedValue(searchQuery, 250);

  useEffect(() => {
    if (urlTab === "supplier" || urlTab === "customer") {
      setTab(urlTab);
      setReceivable("0");
      setPayable("0");
      setConfirmSettle(null);
    }
  }, [urlTab, location.key]);

  useEffect(() => {
    setSearchQuery(urlSearch);
  }, [urlSearch, location.key]);
  const [name, setName] = useState("");
  const [phone, setPhone] = useState("");
  const [email, setEmail] = useState("");
  const [openingBalance, setOpeningBalance] = useState("0");
  const [receivable, setReceivable] = useState("0");
  const [payable, setPayable] = useState("0");
  const [isLoading, setIsLoading] = useState(false);
  const [isCreating, setIsCreating] = useState(false);
  const [settlingId, setSettlingId] = useState<string | null>(null);
  const [confirmSettle, setConfirmSettle] = useState<{
    party: Party;
    field: "receivable_balance" | "payable_balance";
    amount: number;
  } | null>(null);
  const [error, setError] = useState<string | null>(null);

  const storeId = activeStore?.store_id;
  const activeStoreIdRef = useRef(storeId);
  activeStoreIdRef.current = storeId;
  const prevStoreIdRef = useRef(storeId);
  const summarySeqRef = useRef(0);

  useEffect(() => {
    const storeChanged = prevStoreIdRef.current !== undefined && prevStoreIdRef.current !== storeId;
    prevStoreIdRef.current = storeId;
    loadSeqRef.current += 1;
    summarySeqRef.current += 1;
    setParties([]);
    setSummary(null);
    setHasMore(false);
    setIsLoadingMore(false);
    if (storeChanged) {
      setSearchQuery("");
    }
    setName("");
    setPhone("");
    setEmail("");
    setOpeningBalance("0");
    setReceivable("0");
    setPayable("0");
    setIsLoading(false);
    setIsCreating(false);
    setSettlingId(null);
    setConfirmSettle(null);
    setError(null);
  }, [storeId]);

  const loadSummary = useCallback(async () => {
    if (!storeId) return;
    const seq = ++summarySeqRef.current;
    try {
      const data = await apiFetch<PartySummary>(`/stores/${storeId}/parties/summary`);
      if (seq !== summarySeqRef.current) return;
      setSummary(data);
    } catch {
      // List endpoint handles error banner; summary falls back cleanly.
    }
  }, [storeId]);

  const loadParties = useCallback(
    async (offset = 0, append = false, limit = PARTIES_PAGE_SIZE) => {
      if (!storeId) return;
      const seq = ++loadSeqRef.current;
      setError(null);
      if (append) {
        setIsLoadingMore(true);
      } else {
        setIsLoading(true);
      }
      try {
        const params = new URLSearchParams({
          party_type: tab,
          limit: String(limit),
          offset: String(offset),
        });
        const trimmedQ = debouncedSearch.trim();
        if (trimmedQ) params.set("q", trimmedQ);
        const data = await apiFetch<Party[]>(`/stores/${storeId}/parties?${params.toString()}`);
        if (seq !== loadSeqRef.current) return;
        const rows = Array.isArray(data) ? data : [];
        setParties((prev) => {
          if (!append) return rows;
          const seen = new Set(prev.map((p) => p.id));
          return [...prev, ...rows.filter((p) => !seen.has(p.id))];
        });
        setHasMore(rows.length === limit);
      } catch (e) {
        if (seq !== loadSeqRef.current) return;
        setError((e as Error).message);
      } finally {
        if (seq === loadSeqRef.current) {
          setIsLoading(false);
          setIsLoadingMore(false);
        }
      }
    },
    [storeId, tab, debouncedSearch]
  );

  useEffect(() => {
    void loadSummary();
  }, [loadSummary]);

  useEffect(() => {
    void loadParties(0, false);
  }, [loadParties]);

  if (!activeStore) return null;

  const canWriteParties = hasPermission(activeStore, "parties:write");
  const hasSearch = searchQuery.trim().length > 0;
  const totalReceivable = summary ? Number(summary.total_receivable) : 0;
  const totalPayable = summary ? Number(summary.total_payable) : 0;

  const handleTabChange = (nextTab: "supplier" | "customer") => {
    setTab(nextTab);
    setReceivable("0");
    setPayable("0");
    setConfirmSettle(null);
  };

  const handleCreate = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!canWriteParties || isCreating) return;
    setError(null);
    setIsCreating(true);
    const targetStoreId = activeStore.store_id;
    try {
      const payload = {
        party_type: tab,
        name: name.trim(),
        phone: phone.trim() || null,
        email: email.trim() || null,
        opening_balance: Number(openingBalance) || 0,
        ...(tab === "customer"
          ? { receivable_balance: Number(receivable) || 0 }
          : { payable_balance: Number(payable) || 0 }),
      };
      await apiFetch(`/stores/${targetStoreId}/parties`, {
        method: "POST",
        body: JSON.stringify(payload),
      });
      void queryClient.invalidateQueries({ queryKey: ["summary", targetStoreId] });
      if (activeStoreIdRef.current !== targetStoreId) return;
      setName("");
      setPhone("");
      setEmail("");
      setOpeningBalance("0");
      setReceivable("0");
      setPayable("0");
      await Promise.all([
        loadSummary(),
        loadParties(0, false, Math.min(200, Math.max(PARTIES_PAGE_SIZE, parties.length))),
      ]);
    } catch (err) {
      if (activeStoreIdRef.current !== targetStoreId) return;
      setError((err as Error).message);
    } finally {
      if (activeStoreIdRef.current === targetStoreId) {
        setIsCreating(false);
      }
    }
  };

  const settleBalance = async (party: Party, field: "receivable_balance" | "payable_balance") => {
    if (!canWriteParties || settlingId !== null) return;
    setError(null);
    setSettlingId(party.id);
    const targetStoreId = activeStore.store_id;
    try {
      await apiFetch(`/stores/${targetStoreId}/parties/${party.id}`, {
        method: "PATCH",
        body: JSON.stringify({ [field]: 0 }),
      });
      void queryClient.invalidateQueries({ queryKey: ["summary", targetStoreId] });
      if (activeStoreIdRef.current !== targetStoreId) return;
      await Promise.all([
        loadSummary(),
        loadParties(0, false, Math.min(200, Math.max(PARTIES_PAGE_SIZE, parties.length))),
      ]);
    } catch (err) {
      if (activeStoreIdRef.current !== targetStoreId) return;
      setError((err as Error).message);
    } finally {
      if (activeStoreIdRef.current === targetStoreId) {
        setSettlingId(null);
        setConfirmSettle(null);
      }
    }
  };

  return (
    <div style={{ display: "grid", gridTemplateColumns: "minmax(0, 1fr)", gap: 16 }}>
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 12 }}>
        <div>
          <h2 style={{ margin: 0 }}>Suppliers & Customers</h2>
          <div style={{ fontSize: 13, color: "var(--text-muted)" }}>
            Manage supplier profiles, opening balances, customer receivables, and supplier payables.
          </div>
        </div>
        <div style={{ display: "flex", gap: 10, flexWrap: "wrap" }}>
          <div className="card" style={{ padding: "10px 16px" }}>
            <div style={{ fontSize: 11, color: "var(--text-muted)" }}>Customer Receivables</div>
            <div style={{ fontWeight: 800, color: "var(--success)" }}>
              {activeStore.currency_code} {totalReceivable.toFixed(2)}
            </div>
          </div>
          <div className="card" style={{ padding: "10px 16px" }}>
            <div style={{ fontSize: 11, color: "var(--text-muted)" }}>Supplier Payables</div>
            <div style={{ fontWeight: 800, color: "var(--danger)" }}>
              {activeStore.currency_code} {totalPayable.toFixed(2)}
            </div>
          </div>
        </div>
      </div>

      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 10 }}>
        <div className="tabs" style={{ marginBottom: 0 }}>
          <button className={`tab-btn ${tab === "supplier" ? "active" : ""}`} onClick={() => handleTabChange("supplier")}>
            <Truck size={14} style={{ marginRight: 6, verticalAlign: "middle" }} /> Suppliers
          </button>
          <button className={`tab-btn ${tab === "customer" ? "active" : ""}`} onClick={() => handleTabChange("customer")}>
            <UserCheck size={14} style={{ marginRight: 6, verticalAlign: "middle" }} /> Customers
          </button>
        </div>
        <input
          className="input"
          style={{ maxWidth: 320, flex: "1 1 200px" }}
          placeholder="Search name, phone, email..."
          aria-label="Search parties"
          value={searchQuery}
          onChange={(e) => setSearchQuery(e.target.value)}
        />
      </div>

      {error && <div className="badge badge-danger">{error}</div>}

      {canWriteParties && (
        <form className="card" style={{ padding: 16, display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(160px, 1fr))", gap: 10, alignItems: "end" }} onSubmit={handleCreate}>
          <label style={{ display: "grid", gap: 4, fontSize: 12 }}>
            {tab === "supplier" ? "Supplier Name" : "Customer Name"}
            <input className="input" placeholder={`${tab === "supplier" ? "Supplier" : "Customer"} Name`} maxLength={255} value={name} onChange={(e) => setName(e.target.value)} required />
          </label>
          <label style={{ display: "grid", gap: 4, fontSize: 12 }}>
            Phone
            <input className="input" placeholder="Phone" maxLength={40} value={phone} onChange={(e) => setPhone(e.target.value)} />
          </label>
          <label style={{ display: "grid", gap: 4, fontSize: 12 }}>
            Email
            <input className="input" type="email" placeholder="Email" maxLength={255} value={email} onChange={(e) => setEmail(e.target.value)} />
          </label>
          <label style={{ display: "grid", gap: 4, fontSize: 12 }}>
            Opening Balance
            <input className="input" type="number" step="0.01" placeholder="Opening Balance" value={openingBalance} onChange={(e) => setOpeningBalance(e.target.value)} />
          </label>
          {tab === "customer" ? (
            <label style={{ display: "grid", gap: 4, fontSize: 12 }}>
              Receivable
              <input className="input" type="number" step="0.01" min="0" placeholder="Receivable" value={receivable} onChange={(e) => setReceivable(e.target.value)} />
            </label>
          ) : (
            <label style={{ display: "grid", gap: 4, fontSize: 12 }}>
              Payable
              <input className="input" type="number" step="0.01" min="0" placeholder="Payable" value={payable} onChange={(e) => setPayable(e.target.value)} />
            </label>
          )}
          <button className="btn btn-primary" type="submit" disabled={isCreating}>
            <Plus size={15} /> {isCreating ? "Adding..." : `Add ${tab === "supplier" ? "Supplier" : "Customer"}`}
          </button>
        </form>
      )}

      <div className="card" style={{ padding: 0 }}>
        <div className="table-wrap">
          <table className="table">
          <thead>
            <tr>
              <th>Name</th>
              <th>Contact</th>
              <th>Opening Balance</th>
              <th>{tab === "customer" ? "Receivable" : "Payable"}</th>
              {canWriteParties && <th>Actions</th>}
            </tr>
          </thead>
          <tbody>
            {isLoading && parties.length === 0 ? (
              <tr>
                <td colSpan={canWriteParties ? 5 : 4} style={{ textAlign: "center", padding: 24, color: "var(--text-muted)" }}>
                  Loading...
                </td>
              </tr>
            ) : parties.length === 0 ? (
              <tr>
                <td colSpan={canWriteParties ? 5 : 4} style={{ textAlign: "center", padding: 24, color: "var(--text-muted)" }}>
                  {hasSearch ? `No matching ${tab}s found.` : `No ${tab}s added yet.`}
                </td>
              </tr>
            ) : (
              parties.map((p) => {
                const activeField = tab === "customer" ? "receivable_balance" : "payable_balance";
                const activeBalance = Number(tab === "customer" ? p.receivable_balance : p.payable_balance);
                return (
                  <tr key={p.id}>
                    <td style={{ fontWeight: 700 }}>{p.name}</td>
                    <td style={{ fontSize: 12, color: "var(--text-muted)" }}>
                      {p.phone || "—"} {p.email ? `· ${p.email}` : ""}
                    </td>
                    <td>
                      {activeStore.currency_code} {Number(p.opening_balance).toFixed(2)}
                    </td>
                    <td style={{ fontWeight: 700 }}>
                      {activeStore.currency_code} {activeBalance.toFixed(2)}
                    </td>
                    {canWriteParties && (
                      <td>
                        {activeBalance <= 0 ? (
                          <span className="badge badge-neutral">Settled</span>
                        ) : (
                          <button
                            className="btn btn-secondary"
                            style={{ padding: "5px 10px", fontSize: 12 }}
                            disabled={settlingId !== null}
                            onClick={() =>
                              setConfirmSettle({
                                party: p,
                                field: activeField,
                                amount: activeBalance,
                              })
                            }
                          >
                            {settlingId === p.id ? "Settling..." : "Mark Settled"}
                          </button>
                        )}
                      </td>
                    )}
                  </tr>
                );
              })
            )}
          </tbody>
        </table>
        </div>
      </div>

      {hasMore && (
        <div style={{ display: "flex", justifyContent: "center" }}>
          <button
            type="button"
            className="btn btn-secondary"
            disabled={isLoadingMore}
            onClick={() => void loadParties(parties.length, true)}
          >
            {isLoadingMore ? "Loading..." : "Load More"}
          </button>
        </div>
      )}

      {confirmSettle && (
        <div
          className="modal-backdrop"
          onClick={() => {
            if (settlingId === null) setConfirmSettle(null);
          }}
        >
          <div
            className="modal-card"
            style={{ maxWidth: 420, display: "grid", gap: 12 }}
            onClick={(e) => e.stopPropagation()}
          >
            <h3 style={{ margin: 0 }}>Confirm Settlement</h3>
            <div style={{ fontSize: 14, color: "var(--text-muted)" }}>
              Mark <strong>{confirmSettle.party.name}</strong>&apos;s{" "}
              {confirmSettle.field === "receivable_balance" ? "receivable" : "payable"} balance of{" "}
              <strong>
                {activeStore.currency_code} {confirmSettle.amount.toFixed(2)}
              </strong>{" "}
              as settled (0.00)?
            </div>
            <div style={{ display: "flex", justifyContent: "flex-end", gap: 8 }}>
              <button
                type="button"
                className="btn btn-secondary"
                disabled={settlingId !== null}
                onClick={() => setConfirmSettle(null)}
              >
                Cancel
              </button>
              <button
                type="button"
                className="btn btn-primary"
                disabled={settlingId !== null}
                onClick={() => void settleBalance(confirmSettle.party, confirmSettle.field)}
              >
                {settlingId === confirmSettle.party.id ? "Settling..." : "Confirm Settle"}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

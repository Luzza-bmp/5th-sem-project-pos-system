import { Landmark, Plus, Wallet } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { apiFetch, CashAccount, FinancialEntry, FinancialStatement, hasPermission, LedgerCategory } from "../api/client";
import { useAuth } from "../context/AuthContext";

export function AccountingPage() {
  const { activeStore } = useAuth();
  const [tab, setTab] = useState<"entries" | "accounts" | "categories" | "statement">("entries");
  const [categories, setCategories] = useState<LedgerCategory[]>([]);
  const [accounts, setAccounts] = useState<CashAccount[]>([]);
  const [entries, setEntries] = useState<FinancialEntry[]>([]);
  const [statement, setStatement] = useState<FinancialStatement | null>(null);

  const [entryType, setEntryType] = useState<"income" | "expense">("expense");
  const [categoryId, setCategoryId] = useState("");
  const [accountId, setAccountId] = useState("");
  const [amount, setAmount] = useState("");
  const [description, setDescription] = useState("");

  const [newAccName, setNewAccName] = useState("");
  const [newAccType, setNewAccType] = useState<"cash" | "bank">("cash");
  const [newAccBalance, setNewAccBalance] = useState("0");

  const [newCatName, setNewCatName] = useState("");
  const [newCatKind, setNewCatKind] = useState<"income" | "expense">("expense");

  const [error, setError] = useState<string | null>(null);

  const storeId = activeStore?.store_id;
  const canReadAccounting = hasPermission(activeStore, "accounting:read");
  const canWriteAccounting = hasPermission(activeStore, "accounting:write");

  const loadAll = useCallback(async () => {
    if (!storeId || !canReadAccounting) return;
    try {
      const [cats, accs, ents, stmt] = await Promise.all([
        apiFetch<LedgerCategory[]>(`/stores/${storeId}/accounting/categories`),
        apiFetch<CashAccount[]>(`/stores/${storeId}/accounting/accounts`),
        apiFetch<FinancialEntry[]>(`/stores/${storeId}/accounting/entries`),
        apiFetch<FinancialStatement>(`/stores/${storeId}/accounting/statement`),
      ]);
      setCategories(cats);
      setAccounts(accs);
      setEntries(ents);
      setStatement(stmt);
      if (accs.length > 0) setAccountId((prev) => prev || accs[0].id);
    } catch (e) {
      setError((e as Error).message);
    }
  }, [storeId, canReadAccounting]);

  useEffect(() => {
    void loadAll();
  }, [loadAll]);

  if (!activeStore) return null;

  if (!canReadAccounting) {
    return (
      <div className="card" style={{ padding: 24 }}>
        <h2 style={{ marginTop: 0 }}>Cash &amp; Accounting</h2>
        <div style={{ fontSize: 14, color: "var(--text-muted)" }}>
          You do not have permission to view store accounting records.
        </div>
      </div>
    );
  }

  const handleAddEntry = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!canWriteAccounting) return;
    setError(null);
    try {
      await apiFetch(`/stores/${activeStore.store_id}/accounting/entries`, {
        method: "POST",
        body: JSON.stringify({
          entry_type: entryType,
          category_id: categoryId || null,
          cash_account_id: accountId || null,
          amount: Number(amount),
          description,
        }),
      });
      setAmount("");
      setDescription("");
      await loadAll();
    } catch (err) {
      setError((err as Error).message);
    }
  };

  const handleAddAccount = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!canWriteAccounting) return;
    try {
      await apiFetch(`/stores/${activeStore.store_id}/accounting/accounts`, {
        method: "POST",
        body: JSON.stringify({
          name: newAccName,
          account_type: newAccType,
          balance: Number(newAccBalance) || 0,
        }),
      });
      setNewAccName("");
      setNewAccBalance("0");
      await loadAll();
    } catch (err) {
      setError((err as Error).message);
    }
  };

  const handleAddCategory = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!canWriteAccounting) return;
    try {
      await apiFetch(`/stores/${activeStore.store_id}/accounting/categories`, {
        method: "POST",
        body: JSON.stringify({ name: newCatName, kind: newCatKind }),
      });
      setNewCatName("");
      await loadAll();
    } catch (err) {
      setError((err as Error).message);
    }
  };

  return (
    <div style={{ display: "grid", gap: 16 }}>
      <div>
        <h2 style={{ margin: 0 }}>Cash & Accounting</h2>
        <div style={{ fontSize: 13, color: "var(--text-muted)" }}>
          Income & expense recording, categories, cash accounts, and financial statement generation.
        </div>
      </div>

      <div className="tabs">
        <button className={`tab-btn ${tab === "entries" ? "active" : ""}`} onClick={() => setTab("entries")}>
          Income & Expenses
        </button>
        <button className={`tab-btn ${tab === "accounts" ? "active" : ""}`} onClick={() => setTab("accounts")}>
          Cash Accounts
        </button>
        <button className={`tab-btn ${tab === "categories" ? "active" : ""}`} onClick={() => setTab("categories")}>
          Categories
        </button>
        <button className={`tab-btn ${tab === "statement" ? "active" : ""}`} onClick={() => setTab("statement")}>
          Financial Statement
        </button>
      </div>

      {error && <div className="badge badge-danger">{error}</div>}

      {tab === "entries" && (
        <div style={{ display: "grid", gap: 16 }}>
          {canWriteAccounting && (
            <form className="card" style={{ padding: 16, display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(150px, 1fr))", gap: 10 }} onSubmit={handleAddEntry}>
              <select
                className="select"
                value={entryType}
                onChange={(e) => {
                  setEntryType(e.target.value as "income" | "expense");
                  setCategoryId("");
                }}
              >
                <option value="expense">Expense</option>
                <option value="income">Income</option>
              </select>
              <select className="select" value={categoryId} onChange={(e) => setCategoryId(e.target.value)}>
                <option value="">Select Category</option>
                {categories
                  .filter((c) => c.kind === entryType)
                  .map((c) => (
                    <option key={c.id} value={c.id}>
                      {c.name}
                    </option>
                  ))}
              </select>
              <select className="select" value={accountId} onChange={(e) => setAccountId(e.target.value)}>
                <option value="">Cash Account</option>
                {accounts.map((a) => (
                  <option key={a.id} value={a.id}>
                    {a.name} ({Number(a.balance).toFixed(0)})
                  </option>
                ))}
              </select>
              <input className="input" type="number" step="0.01" min="0.01" placeholder="Amount" value={amount} onChange={(e) => setAmount(e.target.value)} required />
              <input className="input" placeholder="Description" value={description} onChange={(e) => setDescription(e.target.value)} required />
              <button className="btn btn-primary" type="submit">
                <Plus size={15} /> Record
              </button>
            </form>
          )}

          <div className="card" style={{ padding: 0, overflowX: "auto" }}>
            <table className="table">
              <thead>
                <tr>
                  <th>Type</th>
                  <th>Description</th>
                  <th>Amount</th>
                  <th>Date</th>
                </tr>
              </thead>
              <tbody>
                {entries.length === 0 ? (
                  <tr>
                    <td colSpan={4} style={{ textAlign: "center", padding: 24, color: "var(--text-muted)" }}>
                      No income or expense entries recorded yet.
                    </td>
                  </tr>
                ) : (
                  entries.map((en) => (
                    <tr key={en.id}>
                      <td>
                        <span className={`badge ${en.entry_type === "income" ? "badge-success" : "badge-danger"}`}>
                          {en.entry_type.toUpperCase()}
                        </span>
                      </td>
                      <td>{en.description}</td>
                      <td style={{ fontWeight: 700 }}>
                        {activeStore.currency_code} {Number(en.amount).toFixed(2)}
                      </td>
                      <td style={{ fontSize: 12, color: "var(--text-muted)" }}>{new Date(en.entry_date).toLocaleString()}</td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {tab === "accounts" && (
        <div style={{ display: "grid", gap: 16 }}>
          {canWriteAccounting && (
            <form className="card" style={{ padding: 16, display: "flex", gap: 10, flexWrap: "wrap" }} onSubmit={handleAddAccount}>
              <input className="input" style={{ flex: "1 1 200px" }} placeholder="Account Name (e.g., Petty Cash)" value={newAccName} onChange={(e) => setNewAccName(e.target.value)} required />
              <select className="select" style={{ width: 130 }} value={newAccType} onChange={(e) => setNewAccType(e.target.value as "cash" | "bank")}>
                <option value="cash">Cash</option>
                <option value="bank">Bank</option>
              </select>
              <input className="input" style={{ width: 140 }} type="number" step="0.01" placeholder="Opening Balance" value={newAccBalance} onChange={(e) => setNewAccBalance(e.target.value)} />
              <button className="btn btn-primary" type="submit">
                <Wallet size={15} /> Add Account
              </button>
            </form>
          )}
          <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(220px, 1fr))", gap: 14 }}>
            {accounts.map((a) => (
              <div key={a.id} className="card" style={{ padding: 18 }}>
                <div style={{ fontSize: 12, color: "var(--text-muted)", textTransform: "uppercase" }}>{a.account_type}</div>
                <div style={{ fontWeight: 700, fontSize: 16, margin: "4px 0" }}>{a.name}</div>
                <div style={{ fontWeight: 800, fontSize: 20, color: "var(--primary)" }}>
                  {activeStore.currency_code} {Number(a.balance).toFixed(2)}
                </div>
              </div>
            ))}
          </div>
        </div>
      )}

      {tab === "categories" && (
        <div style={{ display: "grid", gap: 16 }}>
          {canWriteAccounting && (
            <form className="card" style={{ padding: 16, display: "flex", gap: 10, flexWrap: "wrap" }} onSubmit={handleAddCategory}>
              <input className="input" style={{ flex: "1 1 220px" }} placeholder="Category Name" value={newCatName} onChange={(e) => setNewCatName(e.target.value)} required />
              <select className="select" style={{ width: 140 }} value={newCatKind} onChange={(e) => setNewCatKind(e.target.value as "income" | "expense")}>
                <option value="expense">Expense</option>
                <option value="income">Income</option>
              </select>
              <button className="btn btn-primary" type="submit">
                Add Category
              </button>
            </form>
          )}
          <div className="grid-2">
            <div className="card" style={{ padding: 16 }}>
              <h4 style={{ marginTop: 0, color: "var(--success)" }}>Income Categories</h4>
              {categories.filter((c) => c.kind === "income").map((c) => (
                <div key={c.id} style={{ padding: "6px 0", borderBottom: "1px solid var(--border)" }}>{c.name}</div>
              ))}
            </div>
            <div className="card" style={{ padding: 16 }}>
              <h4 style={{ marginTop: 0, color: "var(--danger)" }}>Expense Categories</h4>
              {categories.filter((c) => c.kind === "expense").map((c) => (
                <div key={c.id} style={{ padding: "6px 0", borderBottom: "1px solid var(--border)" }}>{c.name}</div>
              ))}
            </div>
          </div>
        </div>
      )}

      {tab === "statement" && statement && (
        <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(min(300px, 100%), 1fr))", gap: 16 }}>
          <div className="card" style={{ padding: 20 }}>
            <div style={{ display: "flex", alignItems: "center", gap: 8, fontWeight: 700, marginBottom: 14 }}>
              <Landmark size={18} /> Profit & Loss Statement
            </div>
            <div style={{ display: "grid", gap: 8, fontSize: 14 }}>
              <div style={{ display: "flex", justifyContent: "space-between" }}>
                <span>POS Sales Income</span>
                <strong>{statement.currency_code} {statement.income.pos_sales.toFixed(2)}</strong>
              </div>
              <div style={{ display: "flex", justifyContent: "space-between" }}>
                <span>Other Income</span>
                <strong>{statement.currency_code} {statement.income.other_income.toFixed(2)}</strong>
              </div>
              <div style={{ display: "flex", justifyContent: "space-between", borderTop: "1px solid var(--border)", paddingTop: 6 }}>
                <span>Total Income</span>
                <strong style={{ color: "var(--success)" }}>{statement.currency_code} {statement.income.total_income.toFixed(2)}</strong>
              </div>
              <div style={{ display: "flex", justifyContent: "space-between", marginTop: 8 }}>
                <span>POS Purchases</span>
                <strong>{statement.currency_code} {statement.expenses.pos_purchases.toFixed(2)}</strong>
              </div>
              <div style={{ display: "flex", justifyContent: "space-between" }}>
                <span>Operating Expenses</span>
                <strong>{statement.currency_code} {statement.expenses.operating_expenses.toFixed(2)}</strong>
              </div>
              <div style={{ display: "flex", justifyContent: "space-between", borderTop: "1px solid var(--border)", paddingTop: 6 }}>
                <span>Total Expenses</span>
                <strong style={{ color: "var(--danger)" }}>{statement.currency_code} {statement.expenses.total_expenses.toFixed(2)}</strong>
              </div>
              <div style={{ display: "flex", justifyContent: "space-between", borderTop: "2px solid var(--border)", paddingTop: 10, fontSize: 16 }}>
                <strong>Net Profit</strong>
                <strong style={{ color: statement.net_profit >= 0 ? "var(--success)" : "var(--danger)" }}>
                  {statement.currency_code} {statement.net_profit.toFixed(2)}
                </strong>
              </div>
            </div>
          </div>

          <div className="card" style={{ padding: 20 }}>
            <div style={{ fontWeight: 700, marginBottom: 14 }}>Balance Position</div>
            <div style={{ display: "grid", gap: 8, fontSize: 14 }}>
              <div style={{ display: "flex", justifyContent: "space-between" }}>
                <span>Cash & Bank Accounts</span>
                <strong>{statement.currency_code} {statement.balance_sheet.cash_and_bank.toFixed(2)}</strong>
              </div>
              <div style={{ display: "flex", justifyContent: "space-between" }}>
                <span>Customer Receivables (+)</span>
                <strong>{statement.currency_code} {statement.balance_sheet.accounts_receivable.toFixed(2)}</strong>
              </div>
              <div style={{ display: "flex", justifyContent: "space-between" }}>
                <span>Supplier Payables (-)</span>
                <strong>{statement.currency_code} {statement.balance_sheet.accounts_payable.toFixed(2)}</strong>
              </div>
              <div style={{ display: "flex", justifyContent: "space-between", borderTop: "2px solid var(--border)", paddingTop: 10, fontSize: 16 }}>
                <strong>Net Cash Position</strong>
                <strong>{statement.currency_code} {statement.balance_sheet.net_position.toFixed(2)}</strong>
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

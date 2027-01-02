import { useQueryClient } from "@tanstack/react-query";
import { Landmark, Plus, Wallet } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { apiFetch, CashAccount, FinancialEntry, FinancialStatement, hasPermission, LedgerCategory } from "../api/client";
import { useAuth } from "../context/AuthContext";

const ENTRIES_PAGE_SIZE = 50;

export function AccountingPage() {
  const { activeStore } = useAuth();
  const queryClient = useQueryClient();
  const loadSeqRef = useRef(0);
  const [tab, setTab] = useState<"entries" | "accounts" | "categories" | "statement">("entries");
  const [categories, setCategories] = useState<LedgerCategory[]>([]);
  const [accounts, setAccounts] = useState<CashAccount[]>([]);
  const [entries, setEntries] = useState<FinancialEntry[]>([]);
  const [hasMoreEntries, setHasMoreEntries] = useState(false);
  const [isLoadingMore, setIsLoadingMore] = useState(false);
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

  const [isLoading, setIsLoading] = useState(false);
  const [isSubmittingEntry, setIsSubmittingEntry] = useState(false);
  const [isSubmittingAccount, setIsSubmittingAccount] = useState(false);
  const [isSubmittingCategory, setIsSubmittingCategory] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const storeId = activeStore?.store_id;
  const activeStoreIdRef = useRef(storeId);
  activeStoreIdRef.current = storeId;
  const canReadAccounting = hasPermission(activeStore, "accounting:read");
  const canWriteAccounting = hasPermission(activeStore, "accounting:write");

  const invalidateAccountingQueries = useCallback(
    (targetStoreId: string) => {
      void queryClient.invalidateQueries({ queryKey: ["summary", targetStoreId] });
      void queryClient.invalidateQueries({ queryKey: ["analytics", targetStoreId] });
      void queryClient.invalidateQueries({ queryKey: ["products", targetStoreId] });
      void queryClient.invalidateQueries({ queryKey: ["stock-movements", targetStoreId] });
    },
    [queryClient]
  );

  useEffect(() => {
    setCategories([]);
    setAccounts([]);
    setEntries([]);
    setHasMoreEntries(false);
    setIsLoadingMore(false);
    setStatement(null);
    setCategoryId("");
    setAccountId("");
    setAmount("");
    setDescription("");
    setNewAccName("");
    setNewAccBalance("0");
    setNewCatName("");
    setIsLoading(Boolean(storeId && canReadAccounting));
    setIsSubmittingEntry(false);
    setIsSubmittingAccount(false);
    setIsSubmittingCategory(false);
    setError(null);
  }, [storeId, canReadAccounting]);

  const loadAll = useCallback(async () => {
    if (!storeId || !canReadAccounting) return;
    const seq = ++loadSeqRef.current;
    setError(null);
    setIsLoading(true);
    try {
      const [cats, accs, ents, stmt] = await Promise.all([
        apiFetch<LedgerCategory[]>(`/stores/${storeId}/accounting/categories`),
        apiFetch<CashAccount[]>(`/stores/${storeId}/accounting/accounts`),
        apiFetch<FinancialEntry[]>(`/stores/${storeId}/accounting/entries?limit=${ENTRIES_PAGE_SIZE}&offset=0`),
        apiFetch<FinancialStatement>(`/stores/${storeId}/accounting/statement`),
      ]);
      if (seq !== loadSeqRef.current) return;
      setCategories(cats);
      setAccounts(accs);
      setEntries(ents);
      setHasMoreEntries(ents.length === ENTRIES_PAGE_SIZE);
      setStatement(stmt);
      setAccountId((prev) =>
        accs.some((a) => a.id === prev) ? prev : accs.find((a) => a.is_default)?.id ?? accs[0]?.id ?? ""
      );
      setCategoryId((prev) => (cats.some((c) => c.id === prev) ? prev : ""));
    } catch (e) {
      if (seq !== loadSeqRef.current) return;
      setError((e as Error).message);
    } finally {
      if (seq === loadSeqRef.current) {
        setIsLoading(false);
      }
    }
  }, [storeId, canReadAccounting]);

  useEffect(() => {
    void loadAll();
  }, [loadAll]);

  const loadMoreEntries = useCallback(async () => {
    if (!storeId || !canReadAccounting || isLoadingMore || !hasMoreEntries) return;
    const seq = loadSeqRef.current;
    setError(null);
    setIsLoadingMore(true);
    try {
      const nextPage = await apiFetch<FinancialEntry[]>(
        `/stores/${storeId}/accounting/entries?limit=${ENTRIES_PAGE_SIZE}&offset=${entries.length}`
      );
      if (seq !== loadSeqRef.current || activeStoreIdRef.current !== storeId) return;
      setEntries((prev) => [...prev, ...nextPage]);
      setHasMoreEntries(nextPage.length === ENTRIES_PAGE_SIZE);
    } catch (e) {
      if (seq === loadSeqRef.current) {
        setError((e as Error).message);
      }
    } finally {
      if (seq === loadSeqRef.current) {
        setIsLoadingMore(false);
      }
    }
  }, [storeId, canReadAccounting, isLoadingMore, hasMoreEntries, entries.length]);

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
    if (!canWriteAccounting || isSubmittingEntry) return;
    setError(null);
    setIsSubmittingEntry(true);
    const targetStoreId = activeStore.store_id;
    try {
      await apiFetch(`/stores/${targetStoreId}/accounting/entries`, {
        method: "POST",
        body: JSON.stringify({
          entry_type: entryType,
          category_id: categoryId || null,
          cash_account_id: accountId || null,
          amount: Number(amount),
          description,
        }),
      });
      invalidateAccountingQueries(targetStoreId);
      if (activeStoreIdRef.current !== targetStoreId) return;
      setAmount("");
      setDescription("");
      await loadAll();
    } catch (err) {
      if (activeStoreIdRef.current !== targetStoreId) return;
      setError((err as Error).message);
    } finally {
      if (activeStoreIdRef.current === targetStoreId) {
        setIsSubmittingEntry(false);
      }
    }
  };

  const handleAddAccount = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!canWriteAccounting || isSubmittingAccount) return;
    setError(null);
    setIsSubmittingAccount(true);
    const targetStoreId = activeStore.store_id;
    try {
      await apiFetch(`/stores/${targetStoreId}/accounting/accounts`, {
        method: "POST",
        body: JSON.stringify({
          name: newAccName,
          account_type: newAccType,
          balance: Number(newAccBalance) || 0,
        }),
      });
      invalidateAccountingQueries(targetStoreId);
      if (activeStoreIdRef.current !== targetStoreId) return;
      setNewAccName("");
      setNewAccBalance("0");
      await loadAll();
    } catch (err) {
      if (activeStoreIdRef.current !== targetStoreId) return;
      setError((err as Error).message);
    } finally {
      if (activeStoreIdRef.current === targetStoreId) {
        setIsSubmittingAccount(false);
      }
    }
  };

  const handleAddCategory = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!canWriteAccounting || isSubmittingCategory) return;
    setError(null);
    setIsSubmittingCategory(true);
    const targetStoreId = activeStore.store_id;
    try {
      await apiFetch(`/stores/${targetStoreId}/accounting/categories`, {
        method: "POST",
        body: JSON.stringify({ name: newCatName, kind: newCatKind }),
      });
      if (activeStoreIdRef.current !== targetStoreId) return;
      setNewCatName("");
      await loadAll();
    } catch (err) {
      if (activeStoreIdRef.current !== targetStoreId) return;
      setError((err as Error).message);
    } finally {
      if (activeStoreIdRef.current === targetStoreId) {
        setIsSubmittingCategory(false);
      }
    }
  };

  return (
    <div style={{ display: "grid", gridTemplateColumns: "minmax(0, 1fr)", gap: 16 }}>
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
        <div style={{ display: "grid", gridTemplateColumns: "minmax(0, 1fr)", gap: 16 }}>
          {canWriteAccounting && (
            <form className="card" style={{ padding: 16, display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(min(150px, 100%), 1fr))", gap: 10 }} onSubmit={handleAddEntry}>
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
              <button className="btn btn-primary" type="submit" disabled={isSubmittingEntry}>
                <Plus size={15} /> {isSubmittingEntry ? "Recording..." : "Record"}
              </button>
            </form>
          )}

          <div className="card" style={{ padding: 0 }}>
            <div className="table-wrap">
              <table className="table">
              <thead>
                <tr>
                  <th>Type</th>
                  <th>Category</th>
                  <th>Cash Account</th>
                  <th>Description</th>
                  <th>Amount</th>
                  <th>Date</th>
                </tr>
              </thead>
              <tbody>
                {isLoading && entries.length === 0 ? (
                  <tr>
                    <td colSpan={6} style={{ textAlign: "center", padding: 24, color: "var(--text-muted)" }}>
                      Loading entries...
                    </td>
                  </tr>
                ) : entries.length === 0 ? (
                  <tr>
                    <td colSpan={6} style={{ textAlign: "center", padding: 24, color: "var(--text-muted)" }}>
                      No income or expense entries recorded yet.
                    </td>
                  </tr>
                ) : (
                  entries.map((en) => {
                    const catName =
                      en.category_name ??
                      categories.find((c) => c.id === en.category_id)?.name ??
                      "—";
                    const accName =
                      en.cash_account_name ??
                      accounts.find((a) => a.id === en.cash_account_id)?.name ??
                      "—";
                    return (
                      <tr key={en.id}>
                        <td>
                          <span className={`badge ${en.entry_type === "income" ? "badge-success" : "badge-danger"}`}>
                            {en.entry_type.toUpperCase()}
                          </span>
                        </td>
                        <td>{catName}</td>
                        <td>{accName}</td>
                        <td>{en.description}</td>
                        <td style={{ fontWeight: 700 }}>
                          {activeStore.currency_code} {Number(en.amount).toFixed(2)}
                        </td>
                        <td style={{ fontSize: 12, color: "var(--text-muted)" }}>{new Date(en.entry_date).toLocaleString()}</td>
                      </tr>
                    );
                  })
                )}
              </tbody>
              </table>
            </div>
            {hasMoreEntries && (
              <div style={{ padding: 12, borderTop: "1px solid var(--border)", display: "flex", justifyContent: "center" }}>
                <button
                  type="button"
                  className="btn btn-secondary"
                  onClick={() => void loadMoreEntries()}
                  disabled={isLoadingMore}
                >
                  {isLoadingMore ? "Loading..." : "Load More"}
                </button>
              </div>
            )}
          </div>
        </div>
      )}

      {tab === "accounts" && (
        <div style={{ display: "grid", gridTemplateColumns: "minmax(0, 1fr)", gap: 16 }}>
          {canWriteAccounting && (
            <form className="card" style={{ padding: 16, display: "flex", gap: 10, flexWrap: "wrap" }} onSubmit={handleAddAccount}>
              <input className="input" style={{ flex: "1 1 200px", minWidth: 0 }} placeholder="Account Name (e.g., Petty Cash)" value={newAccName} onChange={(e) => setNewAccName(e.target.value)} required />
              <select className="select" style={{ flex: "1 1 120px", minWidth: 0, maxWidth: "100%" }} value={newAccType} onChange={(e) => setNewAccType(e.target.value as "cash" | "bank")}>
                <option value="cash">Cash</option>
                <option value="bank">Bank</option>
              </select>
              <input className="input" style={{ flex: "1 1 130px", minWidth: 0, maxWidth: "100%" }} type="number" step="0.01" placeholder="Opening Balance" value={newAccBalance} onChange={(e) => setNewAccBalance(e.target.value)} />
              <button className="btn btn-primary" type="submit" disabled={isSubmittingAccount}>
                <Wallet size={15} /> {isSubmittingAccount ? "Adding..." : "Add Account"}
              </button>
            </form>
          )}
          {isLoading && accounts.length === 0 ? (
            <div className="card" style={{ padding: 24, color: "var(--text-muted)" }}>
              Loading cash accounts...
            </div>
          ) : accounts.length === 0 ? (
            <div className="card" style={{ padding: 24, color: "var(--text-muted)" }}>
              No cash accounts yet.
            </div>
          ) : (
            <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(min(220px, 100%), 1fr))", gap: 14 }}>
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
          )}
        </div>
      )}

      {tab === "categories" && (
        <div style={{ display: "grid", gridTemplateColumns: "minmax(0, 1fr)", gap: 16 }}>
          {canWriteAccounting && (
            <form className="card" style={{ padding: 16, display: "flex", gap: 10, flexWrap: "wrap" }} onSubmit={handleAddCategory}>
              <input className="input" style={{ flex: "1 1 200px", minWidth: 0 }} placeholder="Category Name" value={newCatName} onChange={(e) => setNewCatName(e.target.value)} required />
              <select className="select" style={{ flex: "1 1 130px", minWidth: 0, maxWidth: "100%" }} value={newCatKind} onChange={(e) => setNewCatKind(e.target.value as "income" | "expense")}>
                <option value="expense">Expense</option>
                <option value="income">Income</option>
              </select>
              <button className="btn btn-primary" type="submit" disabled={isSubmittingCategory}>
                {isSubmittingCategory ? "Adding..." : "Add Category"}
              </button>
            </form>
          )}
          {isLoading && categories.length === 0 ? (
            <div className="card" style={{ padding: 24, color: "var(--text-muted)" }}>
              Loading categories...
            </div>
          ) : (
            <div className="grid-2">
              <div className="card" style={{ padding: 16 }}>
                <h4 style={{ marginTop: 0, color: "var(--success)" }}>Income Categories</h4>
                {categories.filter((c) => c.kind === "income").length === 0 ? (
                  <div style={{ fontSize: 13, color: "var(--text-muted)", padding: "8px 0" }}>
                    No income categories yet.
                  </div>
                ) : (
                  categories
                    .filter((c) => c.kind === "income")
                    .map((c) => (
                      <div key={c.id} style={{ padding: "6px 0", borderBottom: "1px solid var(--border)" }}>{c.name}</div>
                    ))
                )}
              </div>
              <div className="card" style={{ padding: 16 }}>
                <h4 style={{ marginTop: 0, color: "var(--danger)" }}>Expense Categories</h4>
                {categories.filter((c) => c.kind === "expense").length === 0 ? (
                  <div style={{ fontSize: 13, color: "var(--text-muted)", padding: "8px 0" }}>
                    No expense categories yet.
                  </div>
                ) : (
                  categories
                    .filter((c) => c.kind === "expense")
                    .map((c) => (
                      <div key={c.id} style={{ padding: "6px 0", borderBottom: "1px solid var(--border)" }}>{c.name}</div>
                    ))
                )}
              </div>
            </div>
          )}
        </div>
      )}

      {tab === "statement" && (
        isLoading && !statement ? (
          <div className="card" style={{ padding: 24, color: "var(--text-muted)" }}>
            Loading financial statement...
          </div>
        ) : !statement ? (
          <div className="card" style={{ padding: 24, display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 12 }}>
            <div style={{ color: "var(--text-muted)", fontSize: 14 }}>
              Unable to load financial statement.
            </div>
            <button type="button" className="btn btn-secondary" onClick={() => void loadAll()}>
              Retry
            </button>
          </div>
        ) : (
        <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(min(300px, 100%), 1fr))", gap: 16 }}>
          <div className="card" style={{ padding: 20 }}>
            <div style={{ display: "flex", alignItems: "center", gap: 8, fontWeight: 700, marginBottom: 14 }}>
              <Landmark size={18} /> Profit & Loss Statement
            </div>
            <div style={{ display: "grid", gap: 8, fontSize: 14 }}>
              {statement.income.tax_collected !== undefined && (
                <>
                  <div style={{ display: "flex", justifyContent: "space-between" }}>
                    <span>Gross POS Sales</span>
                    <strong>{statement.currency_code} {(statement.income.gross_pos_sales ?? statement.income.pos_sales).toFixed(2)}</strong>
                  </div>
                  <div style={{ display: "flex", justifyContent: "space-between" }}>
                    <span>Less: Tax Collected</span>
                    <span>-{statement.currency_code} {statement.income.tax_collected.toFixed(2)}</span>
                  </div>
                </>
              )}
              <div style={{ display: "flex", justifyContent: "space-between" }}>
                <span>{statement.income.tax_collected !== undefined ? "POS Sales Income (ex-tax)" : "POS Sales Income"}</span>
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
              {statement.cogs !== undefined && (
                <div style={{ display: "flex", justifyContent: "space-between" }}>
                  <span>Cost of Goods Sold (COGS)</span>
                  <strong>{statement.currency_code} {statement.cogs.toFixed(2)}</strong>
                </div>
              )}
              {statement.gross_profit !== undefined && (
                <div style={{ display: "flex", justifyContent: "space-between", borderTop: "1px solid var(--border)", paddingTop: 6 }}>
                  <span>Gross Profit</span>
                  <strong>{statement.currency_code} {statement.gross_profit.toFixed(2)}</strong>
                </div>
              )}
              <div style={{ display: "flex", justifyContent: "space-between", marginTop: 8 }}>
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
              <div style={{ display: "flex", justifyContent: "space-between", marginTop: 8, paddingTop: 8, borderTop: "1px dashed var(--border)", fontSize: 12, color: "var(--text-muted)" }}>
                <span>Inventory Purchases (ex-tax, cash outflow)</span>
                <span>{statement.currency_code} {statement.expenses.pos_purchases.toFixed(2)}</span>
              </div>
              {(statement.expenses.purchase_tax_paid ?? 0) > 0 && (
                <div style={{ display: "flex", justifyContent: "space-between", fontSize: 12, color: "var(--text-muted)" }}>
                  <span>Purchase Tax Paid</span>
                  <span>{statement.currency_code} {(statement.expenses.purchase_tax_paid ?? 0).toFixed(2)}</span>
                </div>
              )}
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
        )
      )}
    </div>
  );
}

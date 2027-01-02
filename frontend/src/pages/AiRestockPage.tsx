import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Bot, Check, FileSearch, Send, Sparkles, X } from "lucide-react";
import { useState } from "react";
import { apiFetch, Product, RestockBatch } from "../api/client";
import { useAuth } from "../context/AuthContext";

interface ExtractedItem {
  raw_line: string;
  matched_product_id: string | null;
  name: string;
  qty: number;
  unit_price: number;
  requires_review: boolean;
}

export function AiRestockPage() {
  const { activeStore } = useAuth();
  const queryClient = useQueryClient();
  const storeId = activeStore?.store_id ?? "";

  const [tab, setTab] = useState<"restock" | "assistant" | "extract">("restock");
  const [instruction, setInstruction] = useState("");
  const [qtyOverrides, setQtyOverrides] = useState<Record<string, string>>({});
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const [question, setQuestion] = useState("");
  const [qaHistory, setQaHistory] = useState<Array<{ q: string; a: string; tools: string[] }>>([]);

  const [rawBillText, setRawBillText] = useState("2x Wai Wai Noodles 20\n1x Basmati Rice 5kg 1150");
  const [extractedItems, setExtractedItems] = useState<ExtractedItem[]>([]);
  const [extractMsg, setExtractMsg] = useState<string | null>(null);

  const { data: batches = [] } = useQuery({
    queryKey: ["restock-batches", storeId],
    queryFn: () => apiFetch<RestockBatch[]>(`/stores/${storeId}/restock/batches`),
    enabled: Boolean(storeId),
  });

  const { data: products = [] } = useQuery({
    queryKey: ["products", storeId],
    queryFn: () => apiFetch<Product[]>(`/stores/${storeId}/products`),
    enabled: Boolean(storeId),
  });

  const proposeMutation = useMutation({
    mutationFn: () =>
      apiFetch<RestockBatch>(`/stores/${storeId}/restock/propose`, {
        method: "POST",
        body: JSON.stringify({ instruction_text: instruction }),
      }),
    onSuccess: () => {
      setErrorMsg(null);
      setInstruction("");
      void queryClient.invalidateQueries({ queryKey: ["restock-batches", storeId] });
    },
    onError: (e: Error) => setErrorMsg(e.message),
  });

  const resolveMutation = useMutation({
    mutationFn: ({ batchId, lineId, productId }: { batchId: string; lineId: string; productId: string }) =>
      apiFetch(`/stores/${storeId}/restock/batches/${batchId}/lines/${lineId}/resolve`, {
        method: "POST",
        body: JSON.stringify({ product_id: productId }),
      }),
    onSuccess: () => {
      setErrorMsg(null);
      void queryClient.invalidateQueries({ queryKey: ["restock-batches", storeId] });
    },
    onError: (e: Error) => setErrorMsg(e.message),
  });

  const buildApproveDecision = (lineId: string, defaultQty: number) => {
    const rawOverride = qtyOverrides[lineId];
    if (rawOverride === undefined || rawOverride.trim() === "") {
      return { line_id: lineId, action: "approve" as const };
    }
    const parsed = Number(rawOverride);
    if (Number.isInteger(parsed) && parsed > 0 && parsed !== defaultQty) {
      return { line_id: lineId, action: "approve" as const, final_quantity: parsed };
    }
    return { line_id: lineId, action: "approve" as const };
  };

  const reviewMutation = useMutation({
    mutationFn: ({
      batchId,
      decisions,
    }: {
      batchId: string;
      decisions: Array<{ line_id: string; action: "approve" | "reject"; final_quantity?: number }>;
    }) =>
      apiFetch(`/stores/${storeId}/restock/batches/${batchId}/review`, {
        method: "POST",
        body: JSON.stringify({ decisions }),
      }),
    onSuccess: () => {
      setErrorMsg(null);
      void queryClient.invalidateQueries({ queryKey: ["restock-batches", storeId] });
      void queryClient.invalidateQueries({ queryKey: ["products", storeId] });
      void queryClient.invalidateQueries({ queryKey: ["stock-movements", storeId] });
      void queryClient.invalidateQueries({ queryKey: ["summary", storeId] });
      void queryClient.invalidateQueries({ queryKey: ["analytics", storeId] });
    },
    onError: (e: Error) => setErrorMsg(e.message),
  });

  const handleAsk = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!question.trim()) return;
    setErrorMsg(null);
    try {
      const res = await apiFetch<{ answer: string; tools_used: string[] }>(`/stores/${storeId}/ai/ask`, {
        method: "POST",
        body: JSON.stringify({ question }),
      });
      setQaHistory((prev) => [{ q: question, a: res.answer, tools: res.tools_used }, ...prev]);
      setQuestion("");
    } catch (err) {
      setErrorMsg((err as Error).message);
    }
  };

  const handleExtract = async () => {
    setErrorMsg(null);
    setExtractMsg(null);
    try {
      const res = await apiFetch<{ items: ExtractedItem[]; note: string }>(`/stores/${storeId}/ai/extract-transaction`, {
        method: "POST",
        body: JSON.stringify({ raw_text: rawBillText }),
      });
      setExtractedItems(res.items);
      setExtractMsg(res.note);
    } catch (err) {
      setErrorMsg((err as Error).message);
    }
  };

  return (
    <div style={{ display: "grid", gridTemplateColumns: "minmax(0, 1fr)", gap: 18 }}>
      <div>
        <h2 style={{ margin: 0 }}>AI Assistant & Restocking</h2>
        <div style={{ fontSize: 13, color: "var(--text-muted)" }}>
          Store-data Q&A, how-to guidance, transaction extraction with human review, and AI restock approvals.
        </div>
      </div>

      <div className="tabs">
        <button className={`tab-btn ${tab === "restock" ? "active" : ""}`} onClick={() => setTab("restock")}>
          AI Restocking
        </button>
        <button className={`tab-btn ${tab === "assistant" ? "active" : ""}`} onClick={() => setTab("assistant")}>
          Store Q&A & Guide
        </button>
        <button className={`tab-btn ${tab === "extract" ? "active" : ""}`} onClick={() => setTab("extract")}>
          Transaction Extraction (Review)
        </button>
      </div>

      {errorMsg && <div className="badge badge-danger">{errorMsg}</div>}

      {tab === "restock" && (
        <>
          <section className="card" style={{ padding: 20 }}>
            <div style={{ display: "flex", alignItems: "center", gap: 8, fontWeight: 700, fontSize: 17, marginBottom: 6 }}>
              <Sparkles size={18} color="var(--primary)" /> AI Restocking Assistant
            </div>
            <p style={{ margin: "0 0 14px", fontSize: 13, color: "var(--text-muted)" }}>
              Describe incoming stock in plain language. Every proposed line requires human approval.
            </p>
            <div style={{ display: "grid", gap: 10 }}>
              <textarea
                className="input"
                rows={3}
                placeholder='e.g. "Received 24 pcs Wai Wai Noodles and 12 packs Dairy Milk"'
                value={instruction}
                onChange={(e) => setInstruction(e.target.value)}
              />
              <button
                className="btn btn-primary"
                style={{ width: "fit-content" }}
                disabled={!instruction.trim() || proposeMutation.isPending}
                onClick={() => proposeMutation.mutate()}
              >
                <Send size={15} /> {proposeMutation.isPending ? "Parsing..." : "Propose Restock Batch"}
              </button>
            </div>
          </section>

          {batches.map((batch) => {
            const approvableLines = batch.lines.filter(
              (l) => l.status === "pending" && l.matched_product_id
            );
            return (
              <section key={batch.id} className="card" style={{ padding: 18 }}>
                <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 10, marginBottom: 12 }}>
                  <div>
                    <div style={{ fontWeight: 700 }}>{batch.instruction_text}</div>
                    <div style={{ fontSize: 12, color: "var(--text-muted)" }}>
                      Provider: {batch.ai_provider} · Status: {batch.status}
                    </div>
                  </div>
                  {approvableLines.length > 0 && (
                    <button
                      className="btn btn-primary"
                      disabled={reviewMutation.isPending}
                      onClick={() =>
                        reviewMutation.mutate({
                          batchId: batch.id,
                          decisions: approvableLines.map((l) =>
                            buildApproveDecision(l.id, l.requested_qty)
                          ),
                        })
                      }
                    >
                      Approve All ({approvableLines.length})
                    </button>
                  )}
                </div>
                <div className="table-wrap">
                  <table className="table">
                  <thead>
                    <tr>
                      <th>Parsed Item</th>
                      <th>Qty</th>
                      <th>Matched Product</th>
                      <th>Status</th>
                      <th>Action</th>
                    </tr>
                  </thead>
                  <tbody>
                    {batch.lines.map((line) => (
                      <tr key={line.id}>
                        <td>
                          <div>{line.raw_item_name}</div>
                          {line.note && (
                            <div style={{ fontSize: 11, color: "var(--text-muted)" }}>{line.note}</div>
                          )}
                        </td>
                        <td style={{ fontWeight: 700 }}>
                          {line.status === "pending" ? (
                            <input
                              className="input"
                              type="number"
                              min={1}
                              max={100000}
                              aria-label={`Quantity for ${line.raw_item_name}`}
                              value={qtyOverrides[line.id] ?? String(line.requested_qty)}
                              onChange={(e) =>
                                setQtyOverrides((prev) => ({ ...prev, [line.id]: e.target.value }))
                              }
                              style={{ width: 78, padding: "4px 8px" }}
                            />
                          ) : (
                            `+${line.requested_qty}`
                          )}
                        </td>
                        <td>
                          {line.matched_product_name ? (
                            line.matched_product_name
                          ) : (
                            <select
                              className="select"
                              defaultValue=""
                              onChange={(e) => {
                                if (e.target.value) {
                                  resolveMutation.mutate({ batchId: batch.id, lineId: line.id, productId: e.target.value });
                                }
                              }}
                            >
                              <option value="">Select product to match...</option>
                              {products.map((p) => (
                                <option key={p.id} value={p.id}>
                                  {p.name}
                                </option>
                              ))}
                            </select>
                          )}
                        </td>
                        <td>
                          <span className={`badge ${line.status === "approved" ? "badge-success" : "badge-warning"}`}>
                            {line.status}
                          </span>
                        </td>
                        <td>
                          {line.status === "pending" && (
                            <div style={{ display: "flex", gap: 6 }}>
                              <button
                                className="btn btn-secondary"
                                style={{ padding: "5px 8px" }}
                                aria-label={`Approve ${line.raw_item_name}`}
                                disabled={reviewMutation.isPending}
                                onClick={() =>
                                  reviewMutation.mutate({
                                    batchId: batch.id,
                                    decisions: [buildApproveDecision(line.id, line.requested_qty)],
                                  })
                                }
                              >
                                <Check size={13} />
                              </button>
                              <button
                                className="btn btn-secondary"
                                style={{ padding: "5px 8px" }}
                                aria-label={`Reject ${line.raw_item_name}`}
                                disabled={reviewMutation.isPending}
                                onClick={() =>
                                  reviewMutation.mutate({
                                    batchId: batch.id,
                                    decisions: [{ line_id: line.id, action: "reject" }],
                                  })
                                }
                              >
                                <X size={13} />
                              </button>
                            </div>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                  </table>
                </div>
              </section>
            );
          })}
        </>
      )}

      {tab === "assistant" && (
        <div className="card" style={{ padding: 20, display: "grid", gap: 14 }}>
          <div style={{ fontWeight: 700, display: "flex", alignItems: "center", gap: 8 }}>
            <Bot size={18} color="var(--primary)" /> Store Data Q&A & How-To Guide
          </div>
          <form style={{ display: "flex", gap: 8, flexWrap: "wrap" }} onSubmit={handleAsk}>
            <input
              className="input"
              style={{ flex: "1 1 200px", minWidth: 0 }}
              placeholder="Ask about low stock, total sales, or how to import CSV / process returns..."
              value={question}
              onChange={(e) => setQuestion(e.target.value)}
            />
            <button className="btn btn-primary" type="submit" style={{ flexShrink: 0 }}>
              Ask AI
            </button>
          </form>
          <div style={{ display: "grid", gap: 10 }}>
            {qaHistory.map((item, idx) => (
              <div key={idx} style={{ padding: 12, background: "var(--surface-subtle)", borderRadius: 10 }}>
                <div style={{ fontWeight: 700, marginBottom: 4 }}>Q: {item.q}</div>
                <div style={{ fontSize: 14 }}>{item.a}</div>
                <div style={{ fontSize: 11, color: "var(--text-muted)", marginTop: 4 }}>
                  Read-only tools: {item.tools.join(", ")}
                </div>
              </div>
            ))}
          </div>
        </div>
      )}

      {tab === "extract" && (
        <div className="card" style={{ padding: 20, display: "grid", gap: 14 }}>
          <div style={{ fontWeight: 700, display: "flex", alignItems: "center", gap: 8 }}>
            <FileSearch size={18} color="var(--primary)" /> Bill / Receipt Transaction Extraction
          </div>
          <textarea className="input" rows={4} value={rawBillText} onChange={(e) => setRawBillText(e.target.value)} />
          <button className="btn btn-primary" style={{ width: "fit-content" }} onClick={handleExtract}>
            Extract Transaction Info
          </button>
          {extractMsg && <div className="badge badge-info">{extractMsg}</div>}
          {extractedItems.length > 0 && (
            <div className="table-wrap">
              <table className="table">
                <thead>
                  <tr>
                    <th>Extracted Item</th>
                    <th>Qty</th>
                    <th>Unit Price</th>
                    <th>Review Status</th>
                  </tr>
                </thead>
                <tbody>
                  {extractedItems.map((it, idx) => (
                    <tr key={idx}>
                      <td style={{ fontWeight: 600 }}>{it.name}</td>
                      <td>{it.qty}</td>
                      <td>{it.unit_price.toFixed(2)}</td>
                      <td>
                        <span className={`badge ${it.requires_review ? "badge-warning" : "badge-success"}`}>
                          {it.requires_review ? "Needs Manual Match" : "Matched to Catalog"}
                        </span>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}
    </div>
  );
}

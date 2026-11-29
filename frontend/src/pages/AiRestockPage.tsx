import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Check, Sparkles, X } from "lucide-react";
import { useState } from "react";
import { apiFetch, Product, RestockBatch } from "../api/client";
import { useAuth } from "../context/AuthContext";

export function AiRestockPage() {
  const { activeStore } = useAuth();
  const queryClient = useQueryClient();
  const storeId = activeStore?.store_id ?? "";

  const [instruction, setInstruction] = useState("");
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [resolveChoice, setResolveChoice] = useState<Record<string, string>>({});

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
      apiFetch<RestockBatch>(`/stores/${storeId}/restock/batches/${batchId}/lines/${lineId}/resolve`, {
        method: "POST",
        body: JSON.stringify({ product_id: productId }),
      }),
    onSuccess: () => {
      setErrorMsg(null);
      void queryClient.invalidateQueries({ queryKey: ["restock-batches", storeId] });
    },
    onError: (e: Error) => setErrorMsg(e.message),
  });

  const reviewMutation = useMutation({
    mutationFn: ({ batchId, decisions }: { batchId: string; decisions: { line_id: string; action: "approve" | "reject" }[] }) =>
      apiFetch<RestockBatch>(`/stores/${storeId}/restock/batches/${batchId}/review`, {
        method: "POST",
        body: JSON.stringify({ decisions }),
      }),
    onSuccess: () => {
      setErrorMsg(null);
      void queryClient.invalidateQueries({ queryKey: ["restock-batches", storeId] });
      void queryClient.invalidateQueries({ queryKey: ["products", storeId] });
      void queryClient.invalidateQueries({ queryKey: ["summary", storeId] });
    },
    onError: (e: Error) => setErrorMsg(e.message),
  });

  return (
    <div style={{ display: "grid", gap: 20 }}>
      <div className="card">
        <div style={{ display: "flex", alignItems: "center", gap: 8, marginBottom: 6 }}>
          <Sparkles size={18} color="var(--primary)" />
          <h2 style={{ margin: 0, fontSize: 18 }}>AI Inventory Restocking Assistant</h2>
        </div>
        <p style={{ margin: "0 0 14px", fontSize: 13, color: "var(--text-muted)" }}>
          Type restock instructions in plain language. Groq + RapidFuzz will propose matches within{" "}
          <strong>{activeStore?.store_name}</strong> only. Nothing changes in inventory until you approve it.
        </p>

        {errorMsg && (
          <div className="badge badge-danger" style={{ width: "100%", padding: "10px 12px", borderRadius: 10, marginBottom: 12 }}>
            {errorMsg}
          </div>
        )}

        <div style={{ display: "flex", gap: 10, flexWrap: "wrap" }}>
          <input
            className="input"
            style={{ flex: 1, minWidth: 260 }}
            placeholder='e.g., "Add 20 Wai Wai Noodles, 15 Dairy Milk and 10 Coke 500ml"'
            value={instruction}
            onChange={(e) => setInstruction(e.target.value)}
          />
          <button
            className="btn btn-primary"
            disabled={!instruction.trim() || proposeMutation.isPending}
            onClick={() => proposeMutation.mutate()}
          >
            <Sparkles size={16} />
            {proposeMutation.isPending ? "Analyzing..." : "Generate Restock Proposal"}
          </button>
        </div>
      </div>

      {batches.map((batch) => {
        const pendingLines = batch.lines.filter((l) => l.status === "pending");
        return (
          <div key={batch.id} className="card">
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "start", gap: 12, marginBottom: 12 }}>
              <div>
                <div style={{ fontWeight: 700, fontSize: 15 }}>"{batch.instruction_text}"</div>
                <div style={{ fontSize: 12, color: "var(--text-muted)", marginTop: 4 }}>
                  Parser: <strong>{batch.ai_provider}</strong> · {new Date(batch.created_at).toLocaleString()}
                </div>
              </div>
              <div style={{ display: "flex", gap: 8, alignItems: "center" }}>
                <span className={`badge ${batch.status === "approved" ? "badge-success" : batch.status === "rejected" ? "badge-danger" : "badge-warning"}`}>
                  {batch.status}
                </span>
                {pendingLines.length > 0 && (
                  <button
                    className="btn btn-success"
                    style={{ padding: "6px 12px", fontSize: 12 }}
                    disabled={reviewMutation.isPending}
                    onClick={() =>
                      reviewMutation.mutate({
                        batchId: batch.id,
                        decisions: pendingLines.map((l) => ({ line_id: l.id, action: "approve" })),
                      })
                    }
                  >
                    Approve All Matched ({pendingLines.length})
                  </button>
                )}
              </div>
            </div>

            <table className="table">
              <thead>
                <tr>
                  <th>Requested Item</th>
                  <th>Qty</th>
                  <th>Matched Store Product</th>
                  <th>Confidence</th>
                  <th>Status</th>
                  <th>Review</th>
                </tr>
              </thead>
              <tbody>
                {batch.lines.map((line) => (
                  <tr key={line.id}>
                    <td style={{ fontWeight: 600 }}>{line.raw_item_name}</td>
                    <td style={{ fontWeight: 700 }}>+{line.requested_qty}</td>
                    <td>
                      {line.matched_product_name ? (
                        <span>{line.matched_product_name}</span>
                      ) : line.status === "unmatched" ? (
                        <div style={{ display: "flex", gap: 6 }}>
                          <select
                            className="select"
                            style={{ maxWidth: 210 }}
                            value={resolveChoice[line.id] ?? ""}
                            onChange={(e) => setResolveChoice((prev) => ({ ...prev, [line.id]: e.target.value }))}
                          >
                            <option value="">Select store product...</option>
                            {products.map((p) => (
                              <option key={p.id} value={p.id}>
                                {p.name} ({p.stock_qty} {p.unit_type})
                              </option>
                            ))}
                          </select>
                          <button
                            className="btn btn-secondary"
                            style={{ padding: "6px 10px", fontSize: 12 }}
                            disabled={!resolveChoice[line.id]}
                            onClick={() =>
                              resolveMutation.mutate({
                                batchId: batch.id,
                                lineId: line.id,
                                productId: resolveChoice[line.id],
                              })
                            }
                          >
                            Link
                          </button>
                        </div>
                      ) : (
                        <span style={{ color: "var(--text-muted)" }}>Unmatched</span>
                      )}
                    </td>
                    <td>{line.match_confidence.toFixed(0)}%</td>
                    <td>
                      <span
                        className={`badge ${
                          line.status === "approved"
                            ? "badge-success"
                            : line.status === "rejected" || line.status === "unmatched"
                            ? "badge-danger"
                            : "badge-warning"
                        }`}
                      >
                        {line.status}
                      </span>
                    </td>
                    <td>
                      {line.status === "pending" && (
                        <div style={{ display: "flex", gap: 6 }}>
                          <button
                            className="btn btn-success"
                            style={{ padding: "5px 9px" }}
                            onClick={() =>
                              reviewMutation.mutate({
                                batchId: batch.id,
                                decisions: [{ line_id: line.id, action: "approve" }],
                              })
                            }
                          >
                            <Check size={14} />
                          </button>
                          <button
                            className="btn btn-danger"
                            style={{ padding: "5px 9px" }}
                            onClick={() =>
                              reviewMutation.mutate({
                                batchId: batch.id,
                                decisions: [{ line_id: line.id, action: "reject" }],
                              })
                            }
                          >
                            <X size={14} />
                          </button>
                        </div>
                      )}
                      {line.status === "unmatched" && (
                        <button
                          className="btn btn-secondary"
                          style={{ padding: "5px 9px", fontSize: 12 }}
                          onClick={() =>
                            reviewMutation.mutate({
                              batchId: batch.id,
                              decisions: [{ line_id: line.id, action: "reject" }],
                            })
                          }
                        >
                          Dismiss
                        </button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        );
      })}
    </div>
  );
}

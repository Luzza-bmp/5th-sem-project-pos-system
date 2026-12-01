import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Download, FileSpreadsheet, PackagePlus, Upload } from "lucide-react";
import { useState } from "react";
import { apiFetch, Product } from "../api/client";
import { useAuth } from "../context/AuthContext";

const SAMPLE_CSV = `name,sku,category,unit_type,unit_price,cost_price,mrp,stock_qty
Wai Wai Noodles,WW-01,Snacks,pkt,20,16,25,120
Basmati Rice 5kg,BR-05,Grains,bag,1150,980,1250,35`;

export function InventoryPage() {
  const { activeStore } = useAuth();
  const queryClient = useQueryClient();
  const storeId = activeStore?.store_id ?? "";
  const canEdit = activeStore?.role !== "cashier";

  const [tab, setTab] = useState<"catalog" | "downloadable" | "csv">("catalog");
  const [name, setName] = useState("");
  const [sku, setSku] = useState("");
  const [category, setCategory] = useState("General");
  const [unitType, setUnitType] = useState("pcs");
  const [unitPrice, setUnitPrice] = useState("");
  const [costPrice, setCostPrice] = useState("");
  const [mrp, setMrp] = useState("");
  const [stockQty, setStockQty] = useState("0");
  const [photoUrl, setPhotoUrl] = useState("");
  const [variantsText, setVariantsText] = useState("");
  const [metadataText, setMetadataText] = useState("");
  const [isDownloadable, setIsDownloadable] = useState(false);
  const [downloadUrl, setDownloadUrl] = useState("");

  const [csvText, setCsvText] = useState(SAMPLE_CSV);
  const [csvResult, setCsvResult] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const { data: products = [] } = useQuery({
    queryKey: ["products", storeId],
    queryFn: () => apiFetch<Product[]>(`/stores/${storeId}/products`),
    enabled: Boolean(storeId),
  });

  const createMutation = useMutation({
    mutationFn: () =>
      apiFetch<Product>(`/stores/${storeId}/products`, {
        method: "POST",
        body: JSON.stringify({
          name,
          sku: sku || null,
          category,
          unit_type: unitType,
          unit_price: Number(unitPrice),
          cost_price: Number(costPrice || 0),
          mrp: mrp ? Number(mrp) : null,
          stock_qty: Number(stockQty || 0),
          photo_url: photoUrl || null,
          variants_json: variantsText ? JSON.stringify(variantsText.split(",").map((v) => v.trim()).filter(Boolean)) : null,
          metadata_json: metadataText || null,
          is_downloadable: isDownloadable,
          download_url: isDownloadable ? downloadUrl || null : null,
        }),
      }),
    onSuccess: () => {
      setName("");
      setSku("");
      setUnitPrice("");
      setCostPrice("");
      setMrp("");
      setStockQty("0");
      setPhotoUrl("");
      setVariantsText("");
      setMetadataText("");
      setIsDownloadable(false);
      setDownloadUrl("");
      setErrorMsg(null);
      void queryClient.invalidateQueries({ queryKey: ["products", storeId] });
    },
    onError: (e: Error) => setErrorMsg(e.message),
  });

  const handlePhotoFile = (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    const reader = new FileReader();
    reader.onload = () => {
      if (typeof reader.result === "string") setPhotoUrl(reader.result);
    };
    reader.readAsDataURL(file);
  };

  const handleCsvImport = async () => {
    setErrorMsg(null);
    setCsvResult(null);
    try {
      const res = await apiFetch<{ created: number; updated: number; errors: string[] }>(
        `/stores/${storeId}/products/import-csv`,
        {
          method: "POST",
          body: JSON.stringify({ csv_text: csvText }),
        }
      );
      setCsvResult(`Imported: ${res.created} created, ${res.updated} updated, ${res.errors.length} errors.`);
      void queryClient.invalidateQueries({ queryKey: ["products", storeId] });
    } catch (err) {
      setErrorMsg((err as Error).message);
    }
  };

  const downloadableProducts = products.filter((p) => p.is_downloadable);

  return (
    <div style={{ display: "grid", gap: 18 }}>
      <div>
        <h2 style={{ margin: 0 }}>Products, Variants & Catalog</h2>
        <div style={{ fontSize: 13, color: "var(--text-muted)" }}>
          Manage products, variants, photos, metadata, categories, MRP, downloadable items, and CSV import.
        </div>
      </div>

      <div className="tabs">
        <button className={`tab-btn ${tab === "catalog" ? "active" : ""}`} onClick={() => setTab("catalog")}>
          Product Catalog ({products.length})
        </button>
        <button className={`tab-btn ${tab === "downloadable" ? "active" : ""}`} onClick={() => setTab("downloadable")}>
          Downloadable Catalog ({downloadableProducts.length})
        </button>
        {canEdit && (
          <button className={`tab-btn ${tab === "csv" ? "active" : ""}`} onClick={() => setTab("csv")}>
            CSV Import
          </button>
        )}
      </div>

      {errorMsg && <div className="badge badge-danger">{errorMsg}</div>}
      {csvResult && <div className="badge badge-success">{csvResult}</div>}

      {tab === "catalog" && (
        <>
          {canEdit && (
            <form
              className="card"
              style={{ padding: 18, display: "grid", gap: 10 }}
              onSubmit={(e) => {
                e.preventDefault();
                createMutation.mutate();
              }}
            >
              <div style={{ fontWeight: 700, display: "flex", alignItems: "center", gap: 8 }}>
                <PackagePlus size={17} /> Add Product with Variants, Photo & MRP
              </div>
              <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(150px, 1fr))", gap: 10 }}>
                <input className="input" placeholder="Product Name" value={name} onChange={(e) => setName(e.target.value)} required />
                <input className="input" placeholder="SKU" value={sku} onChange={(e) => setSku(e.target.value)} />
                <input className="input" placeholder="Category" value={category} onChange={(e) => setCategory(e.target.value)} />
                <input className="input" placeholder="Unit (pcs, kg)" value={unitType} onChange={(e) => setUnitType(e.target.value)} />
                <input className="input" type="number" step="0.01" placeholder="Selling Price" value={unitPrice} onChange={(e) => setUnitPrice(e.target.value)} required />
                <input className="input" type="number" step="0.01" placeholder="Cost Price" value={costPrice} onChange={(e) => setCostPrice(e.target.value)} />
                <input className="input" type="number" step="0.01" placeholder="MRP (Optional)" value={mrp} onChange={(e) => setMrp(e.target.value)} />
                <input className="input" type="number" placeholder="Opening Stock" value={stockQty} onChange={(e) => setStockQty(e.target.value)} />
              </div>

              <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(220px, 1fr))", gap: 10 }}>
                <input className="input" placeholder="Variants (comma-separated, e.g. Small, Medium, Large)" value={variantsText} onChange={(e) => setVariantsText(e.target.value)} />
                <input className="input" placeholder="Metadata JSON or notes (e.g. Brand: CG)" value={metadataText} onChange={(e) => setMetadataText(e.target.value)} />
                <div style={{ display: "flex", gap: 8, alignItems: "center" }}>
                  <input className="input" placeholder="Photo URL" value={photoUrl} onChange={(e) => setPhotoUrl(e.target.value)} />
                  <label className="btn btn-secondary" style={{ cursor: "pointer", whiteSpace: "nowrap" }}>
                    <Upload size={14} /> Upload
                    <input type="file" accept="image/*" hidden onChange={handlePhotoFile} />
                  </label>
                </div>
              </div>

              <div style={{ display: "flex", alignItems: "center", gap: 12, flexWrap: "wrap" }}>
                <label style={{ display: "flex", alignItems: "center", gap: 6, fontSize: 13 }}>
                  <input type="checkbox" checked={isDownloadable} onChange={(e) => setIsDownloadable(e.target.checked)} />
                  Downloadable Digital Product
                </label>
                {isDownloadable && (
                  <input className="input" style={{ maxWidth: 320 }} placeholder="Download URL (https://...)" value={downloadUrl} onChange={(e) => setDownloadUrl(e.target.value)} />
                )}
                <button className="btn btn-primary" type="submit" disabled={createMutation.isPending} style={{ marginLeft: "auto" }}>
                  Save Product
                </button>
              </div>
            </form>
          )}

          <div className="card" style={{ padding: 0, overflowX: "auto" }}>
            <table className="table">
              <thead>
                <tr>
                  <th>Product</th>
                  <th>Category</th>
                  <th>Variants / Meta</th>
                  <th>Price / MRP</th>
                  <th>Stock</th>
                </tr>
              </thead>
              <tbody>
                {products.map((p) => (
                  <tr key={p.id}>
                    <td>
                      <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
                        {p.photo_url && (
                          <img src={p.photo_url} alt={p.name} style={{ width: 32, height: 32, borderRadius: 6, objectFit: "cover" }} />
                        )}
                        <div>
                          <div style={{ fontWeight: 700 }}>{p.name}</div>
                          <div style={{ fontSize: 12, color: "var(--text-muted)" }}>{p.sku || "No SKU"}</div>
                        </div>
                      </div>
                    </td>
                    <td>{p.category}</td>
                    <td style={{ fontSize: 12, color: "var(--text-muted)" }}>
                      {p.variants_json ? `Variants: ${p.variants_json}` : "Standard"}
                      {p.metadata_json ? ` · ${p.metadata_json}` : ""}
                    </td>
                    <td>
                      <div style={{ fontWeight: 700 }}>
                        {activeStore?.currency_code} {Number(p.unit_price).toFixed(2)}
                      </div>
                      {p.mrp && (
                        <div style={{ fontSize: 11, color: "var(--text-muted)" }}>
                          MRP: {Number(p.mrp).toFixed(2)}
                        </div>
                      )}
                    </td>
                    <td>
                      <span className={`badge ${p.stock_qty === 0 ? "badge-danger" : p.stock_qty <= p.low_stock_threshold ? "badge-warning" : "badge-success"}`}>
                        {p.stock_qty} {p.unit_type}
                      </span>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}

      {tab === "downloadable" && (
        <div className="card" style={{ padding: 18 }}>
          <h3 style={{ marginTop: 0 }}>Downloadable Digital Catalog</h3>
          {downloadableProducts.length === 0 ? (
            <div style={{ color: "var(--text-muted)", fontSize: 13 }}>
              No downloadable products configured yet. Mark a product as "Downloadable Digital Product" when creating it.
            </div>
          ) : (
            <div style={{ display: "grid", gap: 10 }}>
              {downloadableProducts.map((p) => (
                <div key={p.id} style={{ display: "flex", justifyContent: "space-between", alignItems: "center", padding: 12, border: "1px solid var(--border)", borderRadius: 10 }}>
                  <div>
                    <div style={{ fontWeight: 700 }}>{p.name}</div>
                    <div style={{ fontSize: 12, color: "var(--text-muted)" }}>
                      {p.category} · {activeStore?.currency_code} {Number(p.unit_price).toFixed(2)}
                    </div>
                  </div>
                  {p.download_url ? (
                    <a href={p.download_url} target="_blank" rel="noreferrer" className="btn btn-primary" style={{ textDecoration: "none", fontSize: 13 }}>
                      <Download size={14} /> Download
                    </a>
                  ) : (
                    <span className="badge badge-neutral">No URL</span>
                  )}
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      {tab === "csv" && (
        <div className="card" style={{ padding: 18, display: "grid", gap: 12 }}>
          <div style={{ fontWeight: 700, display: "flex", alignItems: "center", gap: 8 }}>
            <FileSpreadsheet size={18} /> Bulk CSV Product Import
          </div>
          <div style={{ fontSize: 12, color: "var(--text-muted)" }}>
            Columns supported: <code>name, sku, category, unit_type, unit_price, cost_price, mrp, stock_qty</code>
          </div>
          <textarea
            className="input"
            rows={7}
            value={csvText}
            onChange={(e) => setCsvText(e.target.value)}
            style={{ fontFamily: "monospace", fontSize: 12 }}
          />
          <button className="btn btn-primary" style={{ width: "fit-content" }} onClick={handleCsvImport}>
            <Upload size={14} /> Import CSV Products
          </button>
        </div>
      )}
    </div>
  );
}

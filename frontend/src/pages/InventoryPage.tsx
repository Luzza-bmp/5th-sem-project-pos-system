import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Archive, Download, FileSpreadsheet, PackagePlus, Pencil, RotateCcw, Search, Trash2, Upload, X } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { useLocation, useSearchParams } from "react-router-dom";
import { apiFetch, hasPermission, Product } from "../api/client";
import { useAuth } from "../context/AuthContext";
import { useDebouncedValue } from "../utils/useDebouncedValue";
import { safeHttpUrl, safeImageUrl } from "../utils/url";

const INVENTORY_PAGE_SIZE = 50;

const SAMPLE_CSV = `name,sku,category,unit_type,unit_price,cost_price,mrp,stock_qty
Wai Wai Noodles,WW-01,Snacks,pkt,20,16,25,120
Basmati Rice 5kg,BR-05,Grains,bag,1150,980,1250,35`;

const ALLOWED_PHOTO_MIME_TYPES = new Set([
  "image/png",
  "image/jpeg",
  "image/webp",
  "image/gif",
]);
const MAX_PHOTO_BYTES = 2 * 1024 * 1024;
const MAX_PHOTO_DATA_URL_LENGTH = 2_800_000;

function parseVariantsToList(variantsJson?: string | null): string[] {
  if (!variantsJson) return [];
  const trimmed = variantsJson.trim();
  if (!trimmed) return [];
  try {
    const parsed: unknown = JSON.parse(trimmed);
    if (Array.isArray(parsed)) {
      return parsed.map((v) => String(v).trim()).filter(Boolean);
    }
    if (parsed && typeof parsed === "object") {
      return Object.entries(parsed)
        .map(([k, v]) => `${k}: ${String(v)}`.trim())
        .filter(Boolean);
    }
  } catch {
    // Fall back to comma-separated text when stored variants are not JSON.
  }
  return trimmed
    .split(",")
    .map((v) => v.trim())
    .filter(Boolean);
}

function parseVariantsToText(variantsJson?: string | null): string {
  return parseVariantsToList(variantsJson).join(", ");
}

function serializeVariantsText(text: string): string | null {
  const items = text
    .split(",")
    .map((v) => v.trim())
    .filter(Boolean);
  return items.length > 0 ? JSON.stringify(items) : null;
}

function parseMetadataToText(metadataJson?: string | null): string {
  if (!metadataJson) return "";
  const trimmed = metadataJson.trim();
  if (!trimmed) return "";
  try {
    const parsed: unknown = JSON.parse(trimmed);
    if (
      parsed &&
      typeof parsed === "object" &&
      !Array.isArray(parsed) &&
      Object.keys(parsed).length === 1 &&
      typeof (parsed as { notes?: unknown }).notes === "string"
    ) {
      return (parsed as { notes: string }).notes;
    }
  } catch {
    // Fall back to raw text for legacy non-JSON metadata.
  }
  return metadataJson;
}

function serializeMetadataText(text: string): string | null {
  const trimmed = text.trim();
  if (!trimmed) return null;
  try {
    JSON.parse(trimmed);
    return trimmed;
  } catch {
    return JSON.stringify({ notes: trimmed });
  }
}

function readPhotoDataUrl(
  e: React.ChangeEvent<HTMLInputElement>,
  onLoad: (url: string) => void,
  onError: (msg: string) => void
) {
  const file = e.target.files?.[0];
  e.target.value = "";
  if (!file) return;
  const mime = file.type.toLowerCase();
  if (!ALLOWED_PHOTO_MIME_TYPES.has(mime)) {
    onError("Unsupported image format. Please upload a PNG, JPEG, WEBP, or GIF image.");
    return;
  }
  if (file.size > MAX_PHOTO_BYTES) {
    onError("Image file is too large. Maximum allowed size is 2 MB.");
    return;
  }
  const reader = new FileReader();
  reader.onload = () => {
    if (typeof reader.result !== "string") return;
    if (reader.result.length > MAX_PHOTO_DATA_URL_LENGTH) {
      onError("Encoded image exceeds maximum allowed size.");
      return;
    }
    onLoad(reader.result);
  };
  reader.onerror = () => {
    onError("Failed to read image file.");
  };
  reader.readAsDataURL(file);
}

function ProductPhotoField({
  value,
  onChange,
  onFileChange,
  placeholder = "Photo URL",
}: {
  value: string;
  onChange: (next: string) => void;
  onFileChange: (e: React.ChangeEvent<HTMLInputElement>) => void;
  placeholder?: string;
}) {
  const isUploadedDataUrl = value.startsWith("data:");
  const previewUrl = safeImageUrl(value);

  return (
    <div style={{ display: "grid", gap: 6, minWidth: 0 }}>
      <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap", minWidth: 0 }}>
        <input
          className="input"
          style={{ flex: "1 1 160px", minWidth: 0 }}
          placeholder={isUploadedDataUrl ? "Uploaded image active — paste URL to replace" : placeholder}
          value={isUploadedDataUrl ? "" : value}
          onChange={(e) => onChange(e.target.value)}
        />
        <label className="btn btn-secondary" style={{ cursor: "pointer", whiteSpace: "nowrap" }}>
          <Upload size={14} /> Upload
          <input
            type="file"
            accept="image/png,image/jpeg,image/webp,image/gif"
            hidden
            onChange={onFileChange}
          />
        </label>
      </div>
      {previewUrl && (
        <div
          style={{
            display: "flex",
            alignItems: "center",
            gap: 8,
            padding: "4px 8px",
            borderRadius: 8,
            border: "1px solid var(--border)",
            background: "var(--bg-subtle, rgba(148,163,184,0.08))",
          }}
        >
          <img
            src={previewUrl}
            alt="Product photo preview"
            style={{ width: 32, height: 32, borderRadius: 6, objectFit: "cover", flexShrink: 0 }}
          />
          <span style={{ fontSize: 12, color: "var(--text-muted)", flex: 1, minWidth: 0 }}>
            {isUploadedDataUrl ? "Uploaded photo" : "External photo"}
          </span>
          <button
            type="button"
            className="btn btn-secondary"
            aria-label="Clear photo"
            style={{ padding: "3px 8px", fontSize: 12 }}
            onClick={() => onChange("")}
          >
            <X size={13} /> Clear
          </button>
        </div>
      )}
    </div>
  );
}

export function InventoryPage() {
  const { activeStore } = useAuth();
  const queryClient = useQueryClient();
  const storeId = activeStore?.store_id ?? "";
  const activeStoreIdRef = useRef(storeId);
  activeStoreIdRef.current = storeId;
  const prevStoreIdRef = useRef(storeId);
  const catalogSeqRef = useRef(0);
  const downloadableSeqRef = useRef(0);
  const canEdit = hasPermission(activeStore, "product:write");

  const location = useLocation();
  const [searchParams, setSearchParams] = useSearchParams();
  const urlSearch = searchParams.get("q") ?? "";
  const [searchQuery, setSearchQuery] = useState(urlSearch);
  const debouncedSearch = useDebouncedValue(searchQuery, 250);
  useEffect(() => {
    setSearchQuery(urlSearch);
  }, [urlSearch, location.key]);

  const [products, setProducts] = useState<Product[]>([]);
  const [isLoading, setIsLoading] = useState(false);
  const [isLoadingMore, setIsLoadingMore] = useState(false);
  const [hasMore, setHasMore] = useState(false);
  const [loadError, setLoadError] = useState<string | null>(null);

  const [downloadableProducts, setDownloadableProducts] = useState<Product[]>([]);
  const [dlLoading, setDlLoading] = useState(false);
  const [dlLoadingMore, setDlLoadingMore] = useState(false);
  const [dlHasMore, setDlHasMore] = useState(false);
  const [dlError, setDlError] = useState<string | null>(null);

  const [tab, setTab] = useState<"catalog" | "downloadable" | "csv">("catalog");
  const [name, setName] = useState("");
  const [sku, setSku] = useState("");
  const [category, setCategory] = useState("General");
  const [unitType, setUnitType] = useState("pcs");
  const [unitPrice, setUnitPrice] = useState("");
  const [costPrice, setCostPrice] = useState("");
  const [mrp, setMrp] = useState("");
  const [stockQty, setStockQty] = useState("0");
  const [lowStockThreshold, setLowStockThreshold] = useState("5");
  const [photoUrl, setPhotoUrl] = useState("");
  const [variantsText, setVariantsText] = useState("");
  const [metadataText, setMetadataText] = useState("");
  const [isDownloadable, setIsDownloadable] = useState(false);
  const [downloadUrl, setDownloadUrl] = useState("");

  const [csvText, setCsvText] = useState(SAMPLE_CSV);
  const [csvResult, setCsvResult] = useState<{ created: number; updated: number; errors: string[] } | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [successMsg, setSuccessMsg] = useState<string | null>(null);

  const [editingProduct, setEditingProduct] = useState<Product | null>(null);
  const [editName, setEditName] = useState("");
  const [editSku, setEditSku] = useState("");
  const [editCategory, setEditCategory] = useState("General");
  const [editUnitType, setEditUnitType] = useState("pcs");
  const [editUnitPrice, setEditUnitPrice] = useState("");
  const [editCostPrice, setEditCostPrice] = useState("");
  const [editMrp, setEditMrp] = useState("");
  const [editLowStockThreshold, setEditLowStockThreshold] = useState("5");
  const [editPhotoUrl, setEditPhotoUrl] = useState("");
  const [editVariantsText, setEditVariantsText] = useState("");
  const [editMetadataText, setEditMetadataText] = useState("");
  const [editIsDownloadable, setEditIsDownloadable] = useState(false);
  const [editDownloadUrl, setEditDownloadUrl] = useState("");
  const [editIsActive, setEditIsActive] = useState(true);
  const [editErrorMsg, setEditErrorMsg] = useState<string | null>(null);
  const [showInactive, setShowInactive] = useState(false);
  const [confirmAction, setConfirmAction] = useState<{ type: "archive" | "delete"; product: Product } | null>(null);
  const [isImportingCsv, setIsImportingCsv] = useState(false);

  const invalidateInventoryQueries = useCallback(
    (targetStoreId: string = storeId) => {
      void queryClient.invalidateQueries({ queryKey: ["products", targetStoreId] });
      void queryClient.invalidateQueries({ queryKey: ["summary", targetStoreId] });
      void queryClient.invalidateQueries({ queryKey: ["analytics", targetStoreId] });
      void queryClient.invalidateQueries({ queryKey: ["stock-movements", targetStoreId] });
      void queryClient.invalidateQueries({ queryKey: ["notifications", targetStoreId] });
    },
    [queryClient, storeId]
  );

  useEffect(() => {
    const storeChanged = prevStoreIdRef.current !== "" && prevStoreIdRef.current !== storeId;
    prevStoreIdRef.current = storeId;
    catalogSeqRef.current += 1;
    downloadableSeqRef.current += 1;
    setTab("catalog");
    setProducts([]);
    setIsLoading(false);
    setIsLoadingMore(false);
    setHasMore(false);
    setLoadError(null);
    setDownloadableProducts([]);
    setDlLoading(false);
    setDlLoadingMore(false);
    setDlHasMore(false);
    setDlError(null);
    setName("");
    setSku("");
    setCategory("General");
    setUnitType("pcs");
    setUnitPrice("");
    setCostPrice("");
    setMrp("");
    setStockQty("0");
    setLowStockThreshold("5");
    setPhotoUrl("");
    setVariantsText("");
    setMetadataText("");
    setIsDownloadable(false);
    setDownloadUrl("");
    setCsvText(SAMPLE_CSV);
    if (storeChanged) {
      setSearchQuery("");
    }
    setEditingProduct(null);
    setEditErrorMsg(null);
    setConfirmAction(null);
    setErrorMsg(null);
    setSuccessMsg(null);
    setCsvResult(null);
    setShowInactive(false);
    setIsImportingCsv(false);
  }, [storeId]);

  useEffect(() => {
    if (!canEdit && tab === "csv") {
      setTab("catalog");
    }
  }, [canEdit, tab]);

  const selectTab = (nextTab: "catalog" | "downloadable" | "csv") => {
    setTab(nextTab);
    setSuccessMsg(null);
    setErrorMsg(null);
    setCsvResult(null);
  };

  const loadProducts = useCallback(
    async (offset = 0, append = false, limit = INVENTORY_PAGE_SIZE) => {
      if (!storeId) return;
      const seq = ++catalogSeqRef.current;
      if (append) {
        setIsLoadingMore(true);
      } else {
        setIsLoading(true);
        setLoadError(null);
      }
      try {
        const params = new URLSearchParams({
          limit: String(limit),
          offset: String(offset),
        });
        if (showInactive) params.set("include_inactive", "true");
        const trimmedQ = debouncedSearch.trim();
        if (trimmedQ) params.set("q", trimmedQ);
        const rows = await apiFetch<Product[]>(`/stores/${storeId}/products?${params.toString()}`);
        if (seq !== catalogSeqRef.current) return;
        const list = Array.isArray(rows) ? rows : [];
        setProducts((prev) => {
          if (!append) return list;
          const seen = new Set(prev.map((p) => p.id));
          return [...prev, ...list.filter((p) => !seen.has(p.id))];
        });
        setHasMore(list.length === limit);
      } catch (err) {
        if (seq !== catalogSeqRef.current) return;
        setLoadError((err as Error).message || "Failed to load products.");
      } finally {
        if (seq === catalogSeqRef.current) {
          setIsLoading(false);
          setIsLoadingMore(false);
        }
      }
    },
    [storeId, showInactive, debouncedSearch]
  );

  const loadDownloadable = useCallback(
    async (offset = 0, append = false, limit = INVENTORY_PAGE_SIZE) => {
      if (!storeId) return;
      const seq = ++downloadableSeqRef.current;
      if (append) {
        setDlLoadingMore(true);
      } else {
        setDlLoading(true);
        setDlError(null);
      }
      try {
        const params = new URLSearchParams({
          downloadable_only: "true",
          limit: String(limit),
          offset: String(offset),
        });
        const rows = await apiFetch<Product[]>(`/stores/${storeId}/products?${params.toString()}`);
        if (seq !== downloadableSeqRef.current) return;
        const list = Array.isArray(rows) ? rows : [];
        setDownloadableProducts((prev) => {
          if (!append) return list;
          const seen = new Set(prev.map((p) => p.id));
          return [...prev, ...list.filter((p) => !seen.has(p.id))];
        });
        setDlHasMore(list.length === limit);
      } catch (err) {
        if (seq !== downloadableSeqRef.current) return;
        setDlError((err as Error).message || "Failed to load downloadable products.");
      } finally {
        if (seq === downloadableSeqRef.current) {
          setDlLoading(false);
          setDlLoadingMore(false);
        }
      }
    },
    [storeId]
  );

  useEffect(() => {
    void loadProducts(0, false);
  }, [loadProducts]);

  useEffect(() => {
    void loadDownloadable(0, false);
  }, [loadDownloadable]);

  const refreshAllInventory = useCallback(
    (targetStoreId: string = storeId) => {
      invalidateInventoryQueries(targetStoreId);
      void loadProducts(0, false, Math.min(200, Math.max(INVENTORY_PAGE_SIZE, products.length)));
      void loadDownloadable(0, false, Math.min(200, Math.max(INVENTORY_PAGE_SIZE, downloadableProducts.length)));
    },
    [invalidateInventoryQueries, loadProducts, loadDownloadable, products.length, downloadableProducts.length, storeId]
  );

  const createMutation = useMutation({
    mutationFn: ({ targetStoreId }: { targetStoreId: string }) =>
      apiFetch<Product>(`/stores/${targetStoreId}/products`, {
        method: "POST",
        body: JSON.stringify({
          name: name.trim(),
          sku: sku || null,
          category: category.trim(),
          unit_type: unitType.trim(),
          unit_price: Number(unitPrice),
          cost_price: Number(costPrice || 0),
          mrp: mrp ? Number(mrp) : null,
          stock_qty: Number(stockQty || 0),
          low_stock_threshold: lowStockThreshold.trim() === "" ? 5 : Math.max(0, Number(lowStockThreshold)),
          photo_url: photoUrl || null,
          variants_json: serializeVariantsText(variantsText),
          metadata_json: serializeMetadataText(metadataText),
          is_downloadable: isDownloadable,
          download_url: isDownloadable ? downloadUrl || null : null,
        }),
      }),
    onSuccess: (_, { targetStoreId }) => {
      invalidateInventoryQueries(targetStoreId);
      if (activeStoreIdRef.current !== targetStoreId) return;
      setName("");
      setSku("");
      setUnitPrice("");
      setCostPrice("");
      setMrp("");
      setStockQty("0");
      setLowStockThreshold("5");
      setPhotoUrl("");
      setVariantsText("");
      setMetadataText("");
      setIsDownloadable(false);
      setDownloadUrl("");
      setErrorMsg(null);
      setSuccessMsg("Product created.");
      refreshAllInventory(targetStoreId);
    },
    onError: (e: Error, { targetStoreId }) => {
      if (activeStoreIdRef.current !== targetStoreId) return;
      setSuccessMsg(null);
      setErrorMsg(e.message);
    },
  });

  const openEditModal = (product: Product) => {
    setEditingProduct(product);
    setEditName(product.name);
    setEditSku(product.sku ?? "");
    setEditCategory(product.category);
    setEditUnitType(product.unit_type);
    setEditUnitPrice(String(product.unit_price));
    setEditCostPrice(String(product.cost_price));
    setEditMrp(product.mrp != null ? String(product.mrp) : "");
    setEditLowStockThreshold(String(product.low_stock_threshold));
    setEditPhotoUrl(product.photo_url ?? "");
    setEditVariantsText(parseVariantsToText(product.variants_json));
    setEditMetadataText(parseMetadataToText(product.metadata_json));
    setEditIsDownloadable(Boolean(product.is_downloadable));
    setEditDownloadUrl(product.download_url ?? "");
    setEditIsActive(product.is_active);
    setEditErrorMsg(null);
  };

  const closeEditModal = () => {
    setEditingProduct(null);
    setEditErrorMsg(null);
  };

  const updateMutation = useMutation({
    mutationFn: ({ targetStoreId, productId }: { targetStoreId: string; productId: string }) =>
      apiFetch<Product>(`/stores/${targetStoreId}/products/${productId}`, {
        method: "PATCH",
        body: JSON.stringify({
          name: editName,
          sku: editSku || null,
          category: editCategory,
          unit_type: editUnitType,
          unit_price: Number(editUnitPrice),
          cost_price: Number(editCostPrice || 0),
          mrp: editMrp ? Number(editMrp) : null,
          low_stock_threshold:
            editLowStockThreshold.trim() === "" ? 0 : Math.max(0, Number(editLowStockThreshold)),
          photo_url: editPhotoUrl || null,
          variants_json: serializeVariantsText(editVariantsText),
          metadata_json: serializeMetadataText(editMetadataText),
          is_downloadable: editIsDownloadable,
          download_url: editIsDownloadable ? editDownloadUrl || null : null,
          is_active: editIsActive,
        }),
      }),
    onSuccess: (_, { targetStoreId }) => {
      invalidateInventoryQueries(targetStoreId);
      if (activeStoreIdRef.current !== targetStoreId) return;
      closeEditModal();
      setErrorMsg(null);
      setSuccessMsg("Product updated.");
      refreshAllInventory(targetStoreId);
    },
    onError: (e: Error, { targetStoreId }) => {
      if (activeStoreIdRef.current !== targetStoreId) return;
      setSuccessMsg(null);
      setEditErrorMsg(e.message);
    },
  });

  const archiveMutation = useMutation({
    mutationFn: ({ targetStoreId, productId }: { targetStoreId: string; productId: string }) =>
      apiFetch<{ status: string; product_id: string; permanent: boolean }>(
        `/stores/${targetStoreId}/products/${productId}`,
        { method: "DELETE" }
      ),
    onSuccess: (_, { targetStoreId }) => {
      invalidateInventoryQueries(targetStoreId);
      if (activeStoreIdRef.current !== targetStoreId) return;
      setConfirmAction(null);
      setErrorMsg(null);
      setSuccessMsg("Product archived.");
      refreshAllInventory(targetStoreId);
    },
    onError: (e: Error, { targetStoreId }) => {
      if (activeStoreIdRef.current !== targetStoreId) return;
      setConfirmAction(null);
      setSuccessMsg(null);
      setErrorMsg(e.message);
    },
  });

  const restoreMutation = useMutation({
    mutationFn: ({ targetStoreId, productId }: { targetStoreId: string; productId: string }) =>
      apiFetch<Product>(`/stores/${targetStoreId}/products/${productId}/restore`, {
        method: "POST",
      }),
    onSuccess: (_, { targetStoreId }) => {
      invalidateInventoryQueries(targetStoreId);
      if (activeStoreIdRef.current !== targetStoreId) return;
      setErrorMsg(null);
      setSuccessMsg("Product restored.");
      refreshAllInventory(targetStoreId);
    },
    onError: (e: Error, { targetStoreId }) => {
      if (activeStoreIdRef.current !== targetStoreId) return;
      setSuccessMsg(null);
      setErrorMsg(e.message);
    },
  });

  const permanentDeleteMutation = useMutation({
    mutationFn: ({ targetStoreId, productId }: { targetStoreId: string; productId: string }) =>
      apiFetch<{ status: string; product_id: string; permanent: boolean }>(
        `/stores/${targetStoreId}/products/${productId}?permanent=true`,
        { method: "DELETE" }
      ),
    onSuccess: (_, { targetStoreId }) => {
      invalidateInventoryQueries(targetStoreId);
      if (activeStoreIdRef.current !== targetStoreId) return;
      setConfirmAction(null);
      setErrorMsg(null);
      setSuccessMsg("Product permanently deleted.");
      refreshAllInventory(targetStoreId);
    },
    onError: (e: Error, { targetStoreId }) => {
      if (activeStoreIdRef.current !== targetStoreId) return;
      setConfirmAction(null);
      setSuccessMsg(null);
      setErrorMsg(e.message);
    },
  });

  const handlePhotoFile = (e: React.ChangeEvent<HTMLInputElement>) =>
    readPhotoDataUrl(
      e,
      (url) => {
        setErrorMsg(null);
        setPhotoUrl(url);
      },
      (msg) => {
        setSuccessMsg(null);
        setErrorMsg(msg);
      }
    );
  const handleEditPhotoFile = (e: React.ChangeEvent<HTMLInputElement>) =>
    readPhotoDataUrl(
      e,
      (url) => {
        setEditErrorMsg(null);
        setEditPhotoUrl(url);
      },
      (msg) => {
        setEditErrorMsg(msg);
      }
    );

  const handleCsvImport = async () => {
    if (isImportingCsv) return;
    setErrorMsg(null);
    setSuccessMsg(null);
    setCsvResult(null);
    setIsImportingCsv(true);
    const targetStoreId = storeId;
    try {
      const res = await apiFetch<{ created: number; updated: number; errors: string[] }>(
        `/stores/${targetStoreId}/products/import-csv`,
        {
          method: "POST",
          body: JSON.stringify({ csv_text: csvText }),
        }
      );
      refreshAllInventory(targetStoreId);
      if (activeStoreIdRef.current !== targetStoreId) return;
      setCsvResult({
        created: res.created,
        updated: res.updated,
        errors: Array.isArray(res.errors) ? res.errors : [],
      });
    } catch (err) {
      if (activeStoreIdRef.current !== targetStoreId) return;
      setErrorMsg((err as Error).message);
    } finally {
      if (activeStoreIdRef.current === targetStoreId) {
        setIsImportingCsv(false);
      }
    }
  };

  const normalizedSearch = searchQuery.trim().toLowerCase();

  return (
    <div style={{ display: "grid", gridTemplateColumns: "minmax(0, 1fr)", gap: 18 }}>
      <div>
        <h2 style={{ margin: 0 }}>Products, Variants & Catalog</h2>
        <div style={{ fontSize: 13, color: "var(--text-muted)" }}>
          Manage products, variants, photos, metadata, categories, MRP, downloadable items, and CSV import.
        </div>
      </div>

      <div className="tabs">
        <button className={`tab-btn ${tab === "catalog" ? "active" : ""}`} onClick={() => selectTab("catalog")}>
          Product Catalog ({products.length}{hasMore ? "+" : ""})
        </button>
        <button className={`tab-btn ${tab === "downloadable" ? "active" : ""}`} onClick={() => selectTab("downloadable")}>
          Downloadable Catalog ({downloadableProducts.length}{dlHasMore ? "+" : ""})
        </button>
        {canEdit && (
          <button className={`tab-btn ${tab === "csv" ? "active" : ""}`} onClick={() => selectTab("csv")}>
            CSV Import
          </button>
        )}
      </div>

      {errorMsg && <div className="badge badge-danger">{errorMsg}</div>}
      {successMsg && <div className="badge badge-success">{successMsg}</div>}
      {csvResult && (
        <div style={{ display: "grid", gap: 8 }}>
          <div
            className={`badge ${
              csvResult.errors.length === 0
                ? "badge-success"
                : csvResult.created > 0 || csvResult.updated > 0
                  ? "badge-warning"
                  : "badge-danger"
            }`}
          >
            {`Imported: ${csvResult.created} created, ${csvResult.updated} updated, ${csvResult.errors.length} errors.`}
          </div>
          {csvResult.errors.length > 0 && (
            <div
              role="alert"
              style={{
                padding: "10px 14px",
                borderRadius: 8,
                fontSize: 13,
                maxHeight: 180,
                overflowY: "auto",
                background:
                  csvResult.created > 0 || csvResult.updated > 0 ? "#fff3e0" : "var(--danger-soft)",
                color: csvResult.created > 0 || csvResult.updated > 0 ? "#b45309" : "var(--danger)",
                border: `1px solid ${
                  csvResult.created > 0 || csvResult.updated > 0 ? "#f59e0b" : "var(--danger)"
                }`,
              }}
            >
              <div style={{ fontWeight: 700, marginBottom: 4 }}>Import errors:</div>
              <ul style={{ margin: 0, paddingLeft: 18 }}>
                {csvResult.errors.map((err, idx) => (
                  <li key={`${idx}-${err}`}>{err}</li>
                ))}
              </ul>
            </div>
          )}
        </div>
      )}

      {tab === "catalog" && (
        <>
          {canEdit && (
            <form
              className="card"
              style={{ padding: 18, display: "grid", gap: 10 }}
              onSubmit={(e) => {
                e.preventDefault();
                if (createMutation.isPending || !storeId) return;
                if (!name.trim() || !category.trim() || !unitType.trim()) {
                  setSuccessMsg(null);
                  setErrorMsg("Product name, category, and unit type are required.");
                  return;
                }
                createMutation.mutate({ targetStoreId: storeId });
              }}
            >
              <div style={{ fontWeight: 700, display: "flex", alignItems: "center", gap: 8 }}>
                <PackagePlus size={17} /> Add Product with Variants, Photo & MRP
              </div>
              <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(min(150px, 100%), 1fr))", gap: 10 }}>
                <label style={{ display: "grid", gap: 4, fontSize: 12 }}>
                  Product Name
                  <input className="input" placeholder="Product Name" value={name} onChange={(e) => setName(e.target.value)} required />
                </label>
                <label style={{ display: "grid", gap: 4, fontSize: 12 }}>
                  SKU
                  <input className="input" placeholder="SKU" value={sku} onChange={(e) => setSku(e.target.value)} />
                </label>
                <label style={{ display: "grid", gap: 4, fontSize: 12 }}>
                  Category
                  <input className="input" placeholder="Category" value={category} onChange={(e) => setCategory(e.target.value)} required />
                </label>
                <label style={{ display: "grid", gap: 4, fontSize: 12 }}>
                  Unit Type
                  <input className="input" placeholder="Unit (pcs, kg)" value={unitType} onChange={(e) => setUnitType(e.target.value)} required />
                </label>
                <label style={{ display: "grid", gap: 4, fontSize: 12 }}>
                  Selling Price
                  <input className="input" type="number" step="0.01" min="0" placeholder="Selling Price" value={unitPrice} onChange={(e) => setUnitPrice(e.target.value)} required />
                </label>
                <label style={{ display: "grid", gap: 4, fontSize: 12 }}>
                  Cost Price
                  <input className="input" type="number" step="0.01" min="0" placeholder="Cost Price" value={costPrice} onChange={(e) => setCostPrice(e.target.value)} />
                </label>
                <label style={{ display: "grid", gap: 4, fontSize: 12 }}>
                  MRP (Optional)
                  <input className="input" type="number" step="0.01" min="0" placeholder="MRP (Optional)" value={mrp} onChange={(e) => setMrp(e.target.value)} />
                </label>
                <label style={{ display: "grid", gap: 4, fontSize: 12 }}>
                  Opening Stock
                  <input className="input" type="number" min="0" placeholder="Opening Stock" value={stockQty} onChange={(e) => setStockQty(e.target.value)} />
                </label>
                <label style={{ display: "grid", gap: 4, fontSize: 12 }}>
                  Low Stock Threshold
                  <input className="input" type="number" min="0" placeholder="Low Stock Threshold" value={lowStockThreshold} onChange={(e) => setLowStockThreshold(e.target.value)} />
                </label>
              </div>

              <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(min(220px, 100%), 1fr))", gap: 10 }}>
                <input className="input" placeholder="Variants (comma-separated, e.g. Small, Medium, Large)" value={variantsText} onChange={(e) => setVariantsText(e.target.value)} />
                <input className="input" placeholder="Metadata JSON or notes (e.g. Brand: CG)" value={metadataText} onChange={(e) => setMetadataText(e.target.value)} />
                <ProductPhotoField
                  value={photoUrl}
                  onChange={setPhotoUrl}
                  onFileChange={handlePhotoFile}
                />
              </div>

              <div style={{ display: "flex", alignItems: "center", gap: 12, flexWrap: "wrap" }}>
                <label style={{ display: "flex", alignItems: "center", gap: 6, fontSize: 13 }}>
                  <input type="checkbox" checked={isDownloadable} onChange={(e) => setIsDownloadable(e.target.checked)} />
                  Downloadable Digital Product
                </label>
                {isDownloadable && (
                  <input className="input" style={{ flex: "1 1 220px", maxWidth: "100%", minWidth: 0 }} placeholder="Download URL (https://...)" value={downloadUrl} onChange={(e) => setDownloadUrl(e.target.value)} />
                )}
                <button className="btn btn-primary" type="submit" disabled={createMutation.isPending} style={{ marginLeft: "auto" }}>
                  Save Product
                </button>
              </div>
            </form>
          )}

          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 12, flexWrap: "wrap" }}>
            <div style={{ position: "relative", flex: "1 1 260px", maxWidth: 360, width: "100%", minWidth: 0 }}>
              <Search size={15} style={{ position: "absolute", left: 11, top: 11, color: "var(--text-muted)" }} />
              <input
                className="input"
                style={{ paddingLeft: 34, paddingRight: searchQuery ? 32 : 12 }}
                aria-label="Search inventory"
                placeholder="Search name, SKU, category..."
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
              />
              {searchQuery && (
                <button
                  type="button"
                  aria-label="Clear search"
                  onClick={() => {
                    setSearchQuery("");
                    if (searchParams.has("q")) {
                      setSearchParams(
                        (prev) => {
                          const next = new URLSearchParams(prev);
                          next.delete("q");
                          return next;
                        },
                        { replace: true }
                      );
                    }
                  }}
                  style={{
                    position: "absolute",
                    right: 8,
                    top: 8,
                    border: "none",
                    background: "transparent",
                    color: "var(--text-muted)",
                    cursor: "pointer",
                    padding: 2,
                  }}
                >
                  <X size={15} />
                </button>
              )}
            </div>
            <label style={{ display: "flex", alignItems: "center", gap: 8, fontSize: 13, cursor: "pointer" }}>
              <input
                type="checkbox"
                checked={showInactive}
                onChange={(e) => setShowInactive(e.target.checked)}
              />
              Show Inactive Products
            </label>
          </div>

          <div className="card" style={{ padding: 0 }}>
            <div className="table-wrap">
              <table className="table">
              <thead>
                <tr>
                  <th>Product</th>
                  <th>Category</th>
                  <th>Variants / Meta</th>
                  <th>Price / MRP</th>
                  <th>Stock</th>
                  {canEdit && <th>Actions</th>}
                </tr>
              </thead>
              <tbody>
                {isLoading ? (
                  <tr>
                    <td colSpan={canEdit ? 6 : 5} style={{ textAlign: "center", padding: 24, color: "var(--text-muted)" }}>
                      Loading products...
                    </td>
                  </tr>
                ) : loadError ? (
                  <tr>
                    <td colSpan={canEdit ? 6 : 5} style={{ textAlign: "center", padding: 24, color: "var(--danger)" }}>
                      <div style={{ display: "grid", gap: 8, justifyItems: "center" }}>
                        <span>{loadError}</span>
                        <button type="button" className="btn btn-secondary" onClick={() => void loadProducts(0, false)}>
                          Retry
                        </button>
                      </div>
                    </td>
                  </tr>
                ) : products.length === 0 ? (
                  <tr>
                    <td colSpan={canEdit ? 6 : 5} style={{ textAlign: "center", padding: 24, color: "var(--text-muted)" }}>
                      {normalizedSearch ? "No products match your search." : "No products yet."}
                    </td>
                  </tr>
                ) : (
                  products.map((p) => (
                  <tr key={p.id} style={p.is_active ? undefined : { opacity: 0.65 }}>
                    <td>
                      <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
                        {safeImageUrl(p.photo_url) && (
                          <img src={safeImageUrl(p.photo_url)!} alt={p.name} style={{ width: 32, height: 32, borderRadius: 6, objectFit: "cover" }} />
                        )}
                        <div>
                          <div style={{ fontWeight: 700, display: "flex", alignItems: "center", gap: 6 }}>
                            <span>{p.name}</span>
                            {!p.is_active && <span className="badge badge-neutral">Inactive</span>}
                          </div>
                          <div style={{ fontSize: 12, color: "var(--text-muted)" }}>{p.sku || "No SKU"}</div>
                        </div>
                      </div>
                    </td>
                    <td>{p.category}</td>
                    <td style={{ fontSize: 12, color: "var(--text-muted)" }}>
                      {(() => {
                        const variantList = parseVariantsToList(p.variants_json);
                        const metaText = parseMetadataToText(p.metadata_json);
                        return (
                          <div style={{ display: "grid", gap: 4 }}>
                            {variantList.length > 0 ? (
                              <div style={{ display: "flex", gap: 4, flexWrap: "wrap" }}>
                                {variantList.map((variant, vIdx) => (
                                  <span key={`${p.id}-v-${vIdx}-${variant}`} className="badge badge-neutral">
                                    {variant}
                                  </span>
                                ))}
                              </div>
                            ) : (
                              <span>Standard</span>
                            )}
                            {metaText && <div>{metaText}</div>}
                          </div>
                        );
                      })()}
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
                    {canEdit && (
                      <td>
                        <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
                          <button
                            type="button"
                            className="btn btn-secondary"
                            style={{ padding: "5px 10px", fontSize: 12 }}
                            onClick={() => openEditModal(p)}
                          >
                            <Pencil size={13} /> Edit
                          </button>
                          {p.is_active ? (
                            <button
                              type="button"
                              className="btn btn-secondary"
                              style={{ padding: "5px 10px", fontSize: 12 }}
                              onClick={() => setConfirmAction({ type: "archive", product: p })}
                            >
                              <Archive size={13} /> Archive
                            </button>
                          ) : (
                            <>
                              <button
                                type="button"
                                className="btn btn-secondary"
                                style={{ padding: "5px 10px", fontSize: 12 }}
                                disabled={restoreMutation.isPending}
                                onClick={() => restoreMutation.mutate({ targetStoreId: storeId, productId: p.id })}
                              >
                                <RotateCcw size={13} /> Restore
                              </button>
                              <button
                                type="button"
                                className="btn btn-danger"
                                style={{ padding: "5px 10px", fontSize: 12 }}
                                onClick={() => setConfirmAction({ type: "delete", product: p })}
                              >
                                <Trash2 size={13} /> Delete
                              </button>
                            </>
                          )}
                        </div>
                      </td>
                    )}
                  </tr>
                  ))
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
                onClick={() => void loadProducts(products.length, true)}
              >
                {isLoadingMore ? "Loading..." : "Load More"}
              </button>
            </div>
          )}
        </>
      )}

      {tab === "downloadable" && (
        <div className="card" style={{ padding: 18 }}>
          <h3 style={{ marginTop: 0 }}>Downloadable Digital Catalog</h3>
          {dlLoading ? (
            <div style={{ color: "var(--text-muted)", fontSize: 13 }}>Loading downloadable products...</div>
          ) : dlError ? (
            <div style={{ display: "flex", alignItems: "center", gap: 10, color: "var(--danger)", fontSize: 13 }}>
              <span>{dlError}</span>
              <button type="button" className="btn btn-secondary" onClick={() => void loadDownloadable(0, false)}>
                Retry
              </button>
            </div>
          ) : downloadableProducts.length === 0 ? (
            <div style={{ color: "var(--text-muted)", fontSize: 13 }}>
              No downloadable products configured yet. Mark a product as "Downloadable Digital Product" when creating it.
            </div>
          ) : (
            <div style={{ display: "grid", gap: 10 }}>
              {downloadableProducts.map((p) => (
                <div key={p.id} style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 10, padding: 12, border: "1px solid var(--border)", borderRadius: 10 }}>
                  <div style={{ minWidth: 0, overflowWrap: "anywhere" }}>
                    <div style={{ fontWeight: 700 }}>{p.name}</div>
                    <div style={{ fontSize: 12, color: "var(--text-muted)" }}>
                      {p.category} · {activeStore?.currency_code} {Number(p.unit_price).toFixed(2)}
                    </div>
                  </div>
                  {safeHttpUrl(p.download_url) ? (
                    <a href={safeHttpUrl(p.download_url)!} target="_blank" rel="noopener noreferrer" className="btn btn-primary" style={{ textDecoration: "none", fontSize: 13 }}>
                      <Download size={14} /> Download
                    </a>
                  ) : (
                    <span className="badge badge-neutral">No URL</span>
                  )}
                </div>
              ))}
              {dlHasMore && (
                <div style={{ display: "flex", justifyContent: "center", marginTop: 6 }}>
                  <button
                    type="button"
                    className="btn btn-secondary"
                    disabled={dlLoadingMore}
                    onClick={() => void loadDownloadable(downloadableProducts.length, true)}
                  >
                    {dlLoadingMore ? "Loading..." : "Load More"}
                  </button>
                </div>
              )}
            </div>
          )}
        </div>
      )}

      {tab === "csv" && canEdit && (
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
          <button className="btn btn-primary" style={{ width: "fit-content" }} onClick={handleCsvImport} disabled={isImportingCsv}>
            <Upload size={14} /> {isImportingCsv ? "Importing..." : "Import CSV Products"}
          </button>
        </div>
      )}

      {editingProduct && (
        <div className="modal-backdrop" onClick={closeEditModal}>
          <form
            className="modal-card"
            style={{ maxWidth: 640, maxHeight: "90vh", overflowY: "auto", display: "grid", gap: 12 }}
            onClick={(e) => e.stopPropagation()}
            onSubmit={(e) => {
              e.preventDefault();
              if (updateMutation.isPending || !editingProduct || !storeId) return;
              updateMutation.mutate({ targetStoreId: storeId, productId: editingProduct.id });
            }}
          >
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
              <h3 style={{ margin: 0 }}>Edit Product</h3>
              <button
                type="button"
                className="btn btn-secondary"
                style={{ padding: "5px 8px" }}
                aria-label="Close edit modal"
                onClick={closeEditModal}
              >
                <X size={15} />
              </button>
            </div>

            {editErrorMsg && <div className="badge badge-danger">{editErrorMsg}</div>}

            <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(min(150px, 100%), 1fr))", gap: 10 }}>
              <label style={{ display: "grid", gap: 4, fontSize: 12 }}>
                Product Name
                <input className="input" value={editName} onChange={(e) => setEditName(e.target.value)} required />
              </label>
              <label style={{ display: "grid", gap: 4, fontSize: 12 }}>
                SKU
                <input className="input" value={editSku} onChange={(e) => setEditSku(e.target.value)} />
              </label>
              <label style={{ display: "grid", gap: 4, fontSize: 12 }}>
                Category
                <input className="input" value={editCategory} onChange={(e) => setEditCategory(e.target.value)} required />
              </label>
              <label style={{ display: "grid", gap: 4, fontSize: 12 }}>
                Unit Type
                <input className="input" value={editUnitType} onChange={(e) => setEditUnitType(e.target.value)} required />
              </label>
              <label style={{ display: "grid", gap: 4, fontSize: 12 }}>
                Selling Price
                <input
                  className="input"
                  type="number"
                  step="0.01"
                  min="0"
                  value={editUnitPrice}
                  onChange={(e) => setEditUnitPrice(e.target.value)}
                  required
                />
              </label>
              <label style={{ display: "grid", gap: 4, fontSize: 12 }}>
                Cost Price
                <input
                  className="input"
                  type="number"
                  step="0.01"
                  min="0"
                  value={editCostPrice}
                  onChange={(e) => setEditCostPrice(e.target.value)}
                />
              </label>
              <label style={{ display: "grid", gap: 4, fontSize: 12 }}>
                MRP (Optional)
                <input
                  className="input"
                  type="number"
                  step="0.01"
                  min="0"
                  value={editMrp}
                  onChange={(e) => setEditMrp(e.target.value)}
                />
              </label>
              <label style={{ display: "grid", gap: 4, fontSize: 12 }}>
                Low Stock Threshold
                <input
                  className="input"
                  type="number"
                  min="0"
                  value={editLowStockThreshold}
                  onChange={(e) => setEditLowStockThreshold(e.target.value)}
                />
              </label>
            </div>

            <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(min(220px, 100%), 1fr))", gap: 10 }}>
              <label style={{ display: "grid", gap: 4, fontSize: 12 }}>
                Variants (comma-separated)
                <input className="input" value={editVariantsText} onChange={(e) => setEditVariantsText(e.target.value)} />
              </label>
              <label style={{ display: "grid", gap: 4, fontSize: 12 }}>
                Metadata / Notes
                <input className="input" value={editMetadataText} onChange={(e) => setEditMetadataText(e.target.value)} />
              </label>
            </div>

            <div style={{ display: "grid", gap: 4, fontSize: 12 }}>
              Photo URL
              <ProductPhotoField
                value={editPhotoUrl}
                onChange={setEditPhotoUrl}
                onFileChange={handleEditPhotoFile}
              />
            </div>

            <div style={{ display: "flex", alignItems: "center", gap: 14, flexWrap: "wrap" }}>
              <label style={{ display: "flex", alignItems: "center", gap: 6, fontSize: 13 }}>
                <input type="checkbox" checked={editIsDownloadable} onChange={(e) => setEditIsDownloadable(e.target.checked)} />
                Downloadable Digital Product
              </label>
              <label style={{ display: "flex", alignItems: "center", gap: 6, fontSize: 13 }}>
                <input type="checkbox" checked={editIsActive} onChange={(e) => setEditIsActive(e.target.checked)} />
                Active Product
              </label>
            </div>

            {editIsDownloadable && (
              <label style={{ display: "grid", gap: 4, fontSize: 12 }}>
                Download URL
                <input className="input" value={editDownloadUrl} onChange={(e) => setEditDownloadUrl(e.target.value)} />
              </label>
            )}

            <div style={{ fontSize: 12, color: "var(--text-muted)" }}>
              Current stock: {editingProduct.stock_qty} {editingProduct.unit_type} (use Stock Operations to adjust stock).
            </div>

            <div style={{ display: "flex", justifyContent: "flex-end", gap: 8, flexWrap: "wrap" }}>
              <button type="button" className="btn btn-secondary" onClick={closeEditModal}>
                Cancel
              </button>
              <button type="submit" className="btn btn-primary" disabled={updateMutation.isPending}>
                {updateMutation.isPending ? "Saving..." : "Save Changes"}
              </button>
            </div>
          </form>
        </div>
      )}
      {confirmAction && (
        <div className="modal-backdrop" onClick={() => setConfirmAction(null)}>
          <div
            className="modal-card"
            style={{ maxWidth: 440, display: "grid", gap: 12 }}
            onClick={(e) => e.stopPropagation()}
          >
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
              <h3 style={{ margin: 0 }}>
                {confirmAction.type === "archive" ? "Archive Product" : "Delete Product Permanently"}
              </h3>
              <button
                type="button"
                className="btn btn-secondary"
                style={{ padding: "5px 8px" }}
                aria-label="Close confirmation modal"
                onClick={() => setConfirmAction(null)}
              >
                <X size={15} />
              </button>
            </div>
            {confirmAction.type === "archive" ? (
              <p style={{ margin: 0, fontSize: 14, color: "var(--text-muted)" }}>
                Archive <strong>{confirmAction.product.name}</strong>? It will be hidden from POS and active inventory, and can be restored anytime via &ldquo;Show Inactive Products&rdquo;.
              </p>
            ) : (
              <p style={{ margin: 0, fontSize: 14, color: "var(--text-muted)" }}>
                Permanently delete <strong>{confirmAction.product.name}</strong>? This cannot be undone and is only allowed for products with no sales, stock movement, restock, or open stock count history.
              </p>
            )}
            <div style={{ display: "flex", justifyContent: "flex-end", gap: 8, flexWrap: "wrap" }}>
              <button type="button" className="btn btn-secondary" onClick={() => setConfirmAction(null)}>
                Cancel
              </button>
              {confirmAction.type === "archive" ? (
                <button
                  type="button"
                  className="btn btn-primary"
                  disabled={archiveMutation.isPending}
                  onClick={() => archiveMutation.mutate({ targetStoreId: storeId, productId: confirmAction.product.id })}
                >
                  {archiveMutation.isPending ? "Archiving..." : "Archive Product"}
                </button>
              ) : (
                <button
                  type="button"
                  className="btn btn-danger"
                  disabled={permanentDeleteMutation.isPending}
                  onClick={() => permanentDeleteMutation.mutate({ targetStoreId: storeId, productId: confirmAction.product.id })}
                >
                  {permanentDeleteMutation.isPending ? "Deleting..." : "Delete Permanently"}
                </button>
              )}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

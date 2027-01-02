import { Search, X } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { apiFetch, Product } from "../api/client";
import { useDebouncedValue } from "../utils/useDebouncedValue";

interface SearchableProductPickerProps {
  storeId: string;
  value: string;
  selectedProduct?: Product | null;
  onChange: (productId: string, product: Product | null) => void;
  allowAll?: boolean;
  allLabel?: string;
  placeholder?: string;
  ariaLabel?: string;
  disabled?: boolean;
  style?: React.CSSProperties;
}

export function SearchableProductPicker({
  storeId,
  value,
  selectedProduct = null,
  onChange,
  allowAll = false,
  allLabel = "All Products",
  placeholder = "Search product by name or SKU...",
  ariaLabel = "Select product",
  disabled = false,
  style,
}: SearchableProductPickerProps) {
  const [query, setQuery] = useState("");
  const debouncedQuery = useDebouncedValue(query, 220);
  const [options, setOptions] = useState<Product[]>([]);
  const [isOpen, setIsOpen] = useState(false);
  const [isLoading, setIsLoading] = useState(false);
  const [cachedSelected, setCachedSelected] = useState<Product | null>(selectedProduct);
  const containerRef = useRef<HTMLDivElement>(null);
  const loadSeqRef = useRef(0);

  useEffect(() => {
    setQuery("");
    setOptions([]);
    setIsOpen(false);
    setCachedSelected(null);
  }, [storeId]);

  useEffect(() => {
    if (selectedProduct && selectedProduct.id === value) {
      setCachedSelected(selectedProduct);
    } else if (!value) {
      setCachedSelected(null);
    }
  }, [value, selectedProduct]);

  const fetchProducts = useCallback(
    async (searchText: string) => {
      if (!storeId) return;
      const seq = ++loadSeqRef.current;
      setIsLoading(true);
      try {
        const params = new URLSearchParams({ limit: "25", offset: "0" });
        const cleaned = searchText.trim();
        if (cleaned) params.set("q", cleaned);
        const rows = await apiFetch<Product[]>(`/stores/${storeId}/products?${params.toString()}`);
        if (seq !== loadSeqRef.current) return;
        setOptions(Array.isArray(rows) ? rows : []);
      } catch {
        if (seq !== loadSeqRef.current) return;
        setOptions([]);
      } finally {
        if (seq === loadSeqRef.current) {
          setIsLoading(false);
        }
      }
    },
    [storeId]
  );

  useEffect(() => {
    if (!isOpen && value) return;
    void fetchProducts(debouncedQuery);
  }, [fetchProducts, debouncedQuery, isOpen, value]);

  useEffect(() => {
    if (!isOpen) return;
    const handleMouseDown = (e: MouseEvent) => {
      if (!containerRef.current?.contains(e.target as Node)) {
        setIsOpen(false);
      }
    };
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        setIsOpen(false);
      }
    };
    document.addEventListener("mousedown", handleMouseDown);
    document.addEventListener("keydown", handleKeyDown);
    return () => {
      document.removeEventListener("mousedown", handleMouseDown);
      document.removeEventListener("keydown", handleKeyDown);
    };
  }, [isOpen]);

  const activeSelection =
    cachedSelected && cachedSelected.id === value
      ? cachedSelected
      : options.find((p) => p.id === value) ?? null;

  const displayText = isOpen
    ? query
    : activeSelection
      ? `${activeSelection.name} (${activeSelection.stock_qty} ${activeSelection.unit_type})`
      : allowAll && !value
        ? allLabel
        : "";

  const handleSelect = (product: Product | null) => {
    setCachedSelected(product);
    setQuery("");
    setIsOpen(false);
    onChange(product ? product.id : "", product);
  };

  return (
    <div ref={containerRef} style={{ position: "relative", minWidth: 0, ...style }}>
      <div style={{ position: "relative", display: "flex", alignItems: "center" }}>
        <Search size={14} style={{ position: "absolute", left: 10, color: "var(--text-muted)", pointerEvents: "none" }} />
        <input
          type="text"
          className="input"
          aria-label={ariaLabel}
          role="combobox"
          aria-expanded={isOpen}
          aria-autocomplete="list"
          disabled={disabled}
          placeholder={placeholder}
          style={{ paddingLeft: 30, paddingRight: (value || query) ? 28 : 10, width: "100%" }}
          value={displayText}
          onFocus={() => {
            setQuery("");
            setIsOpen(true);
          }}
          onChange={(e) => {
            setQuery(e.target.value);
            if (!isOpen) setIsOpen(true);
          }}
        />
        {(value || query) && !disabled && (
          <button
            type="button"
            aria-label={`Clear ${ariaLabel}`}
            onClick={() => {
              setQuery("");
              setCachedSelected(null);
              onChange("", null);
              setIsOpen(true);
            }}
            style={{
              position: "absolute",
              right: 6,
              border: "none",
              background: "transparent",
              color: "var(--text-muted)",
              cursor: "pointer",
              padding: 2,
              display: "flex",
              alignItems: "center",
            }}
          >
            <X size={14} />
          </button>
        )}
      </div>

      {isOpen && !disabled && (
        <div
          className="search-dropdown"
          role="listbox"
          aria-label={`${ariaLabel} options`}
          style={{ maxHeight: 240, overflowY: "auto", width: "100%", minWidth: 220 }}
        >
          {allowAll && (
            <button
              type="button"
              role="option"
              aria-selected={value === ""}
              onClick={() => handleSelect(null)}
              style={{
                width: "100%",
                textAlign: "left",
                padding: "7px 10px",
                border: "none",
                borderRadius: 6,
                background: value === "" ? "var(--primary-soft)" : "transparent",
                cursor: "pointer",
                fontSize: 13,
                fontWeight: value === "" ? 700 : 500,
                color: "var(--text)",
              }}
            >
              {allLabel}
            </button>
          )}

          {isLoading ? (
            <div style={{ padding: "8px 10px", fontSize: 12, color: "var(--text-muted)" }}>
              Searching products...
            </div>
          ) : options.length === 0 ? (
            <div style={{ padding: "8px 10px", fontSize: 12, color: "var(--text-muted)" }}>
              No matching products found.
            </div>
          ) : (
            options.map((p) => {
              const isSelected = p.id === value;
              return (
                <button
                  key={p.id}
                  type="button"
                  role="option"
                  aria-selected={isSelected}
                  onClick={() => handleSelect(p)}
                  style={{
                    width: "100%",
                    textAlign: "left",
                    padding: "7px 10px",
                    border: "none",
                    borderRadius: 6,
                    background: isSelected ? "var(--primary-soft)" : "transparent",
                    cursor: "pointer",
                    fontSize: 13,
                    display: "flex",
                    justifyContent: "space-between",
                    alignItems: "center",
                    gap: 8,
                    color: "var(--text)",
                  }}
                >
                  <span style={{ fontWeight: isSelected ? 700 : 500, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                    {p.name}
                    {p.sku ? ` · ${p.sku}` : ""}
                  </span>
                  <span style={{ fontSize: 11, color: "var(--text-muted)", whiteSpace: "nowrap" }}>
                    {p.stock_qty} {p.unit_type}
                  </span>
                </button>
              );
            })
          )}
        </div>
      )}
    </div>
  );
}

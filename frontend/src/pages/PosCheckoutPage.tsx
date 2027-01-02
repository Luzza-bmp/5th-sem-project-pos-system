import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Minus, Plus, QrCode, Search, ShoppingCart, Trash2, X } from "lucide-react";
import { QRCodeSVG } from "qrcode.react";
import { useEffect, useRef, useState } from "react";
import {
  apiFetch,
  hasPermission,
  Invoice,
  monogramColors,
  NotificationPreferences,
  Payment,
  PaymentCheckResponse,
  PaymentProvider,
  Product,
} from "../api/client";
import { ReceiptModal } from "../components/ReceiptModal";
import { useAuth } from "../context/AuthContext";
import { playCheckoutSuccessBeep } from "../utils/sound";
import { safeHttpUrl, safeImageUrl } from "../utils/url";

interface CartLine {
  product: Product;
  qty: number;
  customPrice?: number;
  priceInput?: string;
}

const NEGATIVE_DISCOUNT_ERROR = "Discount cannot be negative";
const INVALID_DISCOUNT_ERROR = "Discount must be a valid number";

function getDefaultUnitPrice(product: Product, orderType: "sale" | "purchase"): number {
  if (orderType === "purchase" && Number(product.cost_price) > 0) {
    return Number(product.cost_price);
  }
  return Number(product.unit_price);
}

function getEffectiveUnitPrice(
  line: CartLine,
  orderType: "sale" | "purchase",
  canOverridePrice = true
): number {
  if (
    canOverridePrice &&
    line.customPrice !== undefined &&
    Number.isFinite(line.customPrice) &&
    line.customPrice >= 0
  ) {
    return line.customPrice;
  }
  return getDefaultUnitPrice(line.product, orderType);
}

function parseNonNegativeNumber(raw: string): number | null {
  const trimmed = raw.trim();
  if (trimmed === "") return null;
  const parsed = Number(trimmed);
  if (!Number.isFinite(parsed) || parsed < 0) return null;
  return parsed;
}

function parseTaxRateOverride(raw: string): { value: number | null; error: string | null } {
  const trimmed = raw.trim();
  if (trimmed === "") {
    return { value: null, error: null };
  }
  const parsed = Number(trimmed);
  if (!Number.isFinite(parsed)) {
    return { value: null, error: "Tax rate must be a valid number" };
  }
  if (parsed < 0 || parsed > 100) {
    return { value: null, error: "Tax rate must be between 0% and 100%" };
  }
  return { value: parsed, error: null };
}

function sanitizeLoadedSessions(rawSessions: DraftSession[], canPurchase = true): DraftSession[] {
  return rawSessions.map((session) => {
    const orderType: "sale" | "purchase" =
      canPurchase && session.orderType === "purchase" ? "purchase" : "sale";
    const parsedDiscount = parseNonNegativeNumber(String(session.discount ?? "0"));
    const rawTax = String(session.taxRateOverride ?? "");
    const parsedTax = parseTaxRateOverride(rawTax);
    return {
      ...session,
      orderType,
      discount: parsedDiscount === null ? "0" : String(session.discount ?? "0"),
      taxRateOverride: parsedTax.error ? "" : rawTax,
      cart: Array.isArray(session.cart)
        ? session.cart.map((line) => {
            const hasValidCustom =
              line.customPrice !== undefined &&
              Number.isFinite(line.customPrice) &&
              line.customPrice >= 0;
            const defaultPrice = getDefaultUnitPrice(line.product, orderType);
            // Normalize legacy drafts that eagerly persisted the mode default as customPrice.
            const normalizedCustom =
              hasValidCustom && line.customPrice !== defaultPrice ? line.customPrice : undefined;
            return {
              product: line.product,
              qty: line.qty,
              ...(normalizedCustom !== undefined ? { customPrice: normalizedCustom } : {}),
            };
          })
        : [],
      customItems: Array.isArray(session.customItems)
        ? session.customItems.filter(
            (ci) =>
              ci &&
              typeof ci.name === "string" &&
              ci.name.trim().length > 0 &&
              Number.isFinite(ci.qty) &&
              ci.qty >= 1 &&
              Number.isFinite(ci.unit_price) &&
              ci.unit_price >= 0
          )
        : [],
    };
  });
}

interface CustomCartItem {
  id: string;
  name: string;
  qty: number;
  unit_price: number;
}

interface DraftSession {
  id: string;
  label: string;
  orderType: "sale" | "purchase";
  customerName: string;
  discount: string;
  taxRateOverride?: string;
  cart: CartLine[];
  customItems: CustomCartItem[];
}

function makeEmptySession(idx: number): DraftSession {
  return {
    id: `cart-${Date.now()}-${idx}`,
    label: `Cart ${idx}`,
    orderType: "sale",
    customerName: "",
    discount: "0",
    taxRateOverride: "",
    cart: [],
    customItems: [],
  };
}

export function PosCheckoutPage() {
  const { activeStore } = useAuth();
  const queryClient = useQueryClient();
  const storeId = activeStore?.store_id ?? "";
  const activeStoreIdRef = useRef(storeId);
  activeStoreIdRef.current = storeId;
  const canOverridePrice = activeStore?.role === "owner" || activeStore?.role === "manager";
  const canPurchase = hasPermission(activeStore, "product:write");
  const canOverrideFinancials =
    canOverridePrice || hasPermission(activeStore, "orders:manage");
  const storageKey = `pasaley_draft_carts_${storeId}`;

  const [sessionsState, setSessionsState] = useState<{ storeId: string; sessions: DraftSession[] }>(() => ({
    storeId: "",
    sessions: [makeEmptySession(1)],
  }));
  const sessions = sessionsState.sessions;
  const sessionsStoreId = sessionsState.storeId;
  const setSessions = (updater: DraftSession[] | ((prev: DraftSession[]) => DraftSession[])) => {
    setSessionsState((prev) => ({
      storeId: prev.storeId,
      sessions: typeof updater === "function" ? updater(prev.sessions) : updater,
    }));
  };
  const [activeSessionId, setActiveSessionId] = useState<string>("");
  const [search, setSearch] = useState("");
  const [provider, setProvider] = useState<PaymentProvider>("cash");
  const [activePayment, setActivePayment] = useState<{ payment: Payment; invoice: Invoice } | null>(null);
  const [paidReceipt, setPaidReceipt] = useState<Invoice | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const [showCustomModal, setShowCustomModal] = useState(false);
  const [customName, setCustomName] = useState("");
  const [customQty, setCustomQty] = useState("1");
  const [customPrice, setCustomPrice] = useState("");
  const [customItemError, setCustomItemError] = useState<string | null>(null);

  useEffect(() => {
    setActivePayment(null);
    setPolledPayment(null);
    setPollDetail(null);
    setPaidReceipt(null);
    setErrorMsg(null);
    setShowCustomModal(false);
    setCustomName("");
    setCustomQty("1");
    setCustomPrice("");
    setCustomItemError(null);
    setSearch("");
    finalizedPaymentIdRef.current = null;
  }, [storeId]);

  useEffect(() => {
    if (!storeId) return;
    try {
      const raw = localStorage.getItem(storageKey);
      if (raw) {
        const parsed = JSON.parse(raw) as DraftSession[];
        if (Array.isArray(parsed) && parsed.length > 0) {
          const sanitized = sanitizeLoadedSessions(parsed, canPurchase);
          setSessionsState({ storeId, sessions: sanitized });
          setActiveSessionId(sanitized[0].id);
          return;
        }
      }
    } catch {
      // ignore invalid cache
    }
    const fresh = makeEmptySession(1);
    setSessionsState({ storeId, sessions: [fresh] });
    setActiveSessionId(fresh.id);
  }, [storeId, storageKey, canPurchase]);

  useEffect(() => {
    if (!storeId || sessionsStoreId !== storeId || sessions.length === 0) return;
    const persistable = sessions.map((s) => ({
      ...s,
      cart: s.cart.map((l) => ({
        product: l.product,
        qty: l.qty,
        ...(l.customPrice !== undefined ? { customPrice: l.customPrice } : {}),
      })),
    }));
    try {
      localStorage.setItem(storageKey, JSON.stringify(persistable));
    } catch {
      // ignore storage quota/privacy errors
    }
  }, [sessions, sessionsStoreId, storeId, storageKey]);

  const activeSession = sessions.find((s) => s.id === activeSessionId) ?? sessions[0];

  const updateActiveSession = (updater: (s: DraftSession) => DraftSession) => {
    setSessions((prev) => prev.map((s) => (s.id === activeSession.id ? updater(s) : s)));
  };

  const { data: products = [], isLoading } = useQuery({
    queryKey: ["products", storeId, search],
    queryFn: () =>
      apiFetch<Product[]>(`/stores/${storeId}/products${search ? `?q=${encodeURIComponent(search)}` : ""}`),
    enabled: Boolean(storeId),
  });

  const handlePaymentFinalized = (invoice: Invoice, targetStoreId = storeId) => {
    void queryClient.invalidateQueries({ queryKey: ["products", targetStoreId] });
    void queryClient.invalidateQueries({ queryKey: ["stock-movements", targetStoreId] });
    void queryClient.invalidateQueries({ queryKey: ["invoices", targetStoreId] });
    void queryClient.invalidateQueries({ queryKey: ["summary", targetStoreId] });
    void queryClient.invalidateQueries({ queryKey: ["analytics", targetStoreId] });
    void queryClient.invalidateQueries({ queryKey: ["accounting", targetStoreId] });
    void queryClient.invalidateQueries({ queryKey: ["notifications", targetStoreId] });
    if (activeStoreIdRef.current !== targetStoreId) return;
    setErrorMsg(null);
    setActivePayment(null);
    setPaidReceipt(invoice);
    const notifPrefs = queryClient.getQueryData<NotificationPreferences>([
      "notification-preferences",
      targetStoreId,
    ]);
    if (notifPrefs?.sound_enabled) {
      playCheckoutSuccessBeep();
    }
    updateActiveSession((s) => ({
      ...s,
      cart: [],
      customItems: [],
      customerName: "",
      discount: "0",
      taxRateOverride: "",
    }));
  };

  const isTerminalPaymentStatus = (s: string) =>
    s === "verified" || s === "failed" || s === "expired" || s === "refunded";

  const [polledPayment, setPolledPayment] = useState<Payment | null>(null);
  const [pollDetail, setPollDetail] = useState<string | null>(null);
  const finalizedPaymentIdRef = useRef<string | null>(null);
  const handlePaymentFinalizedRef = useRef(handlePaymentFinalized);
  handlePaymentFinalizedRef.current = handlePaymentFinalized;

  const activeKhaltiCheckoutUrl = safeHttpUrl(
    (polledPayment ?? activePayment?.payment)?.checkout_url ?? null
  );
  const isLiveKhaltiPolling = Boolean(
    activePayment &&
      activePayment.payment.store_id === storeId &&
      activePayment.payment.provider === "khalti_test" &&
      activeKhaltiCheckoutUrl &&
      !isTerminalPaymentStatus((polledPayment ?? activePayment.payment).status)
  );

  // Poll POST /payments/{id}/check every 4s for real Khalti payments until a terminal
  // state (verified/failed/expired) is reached and the finalized invoice is returned.
  const paymentStatusQuery = useQuery({
    queryKey: ["paymentStatus", storeId, activePayment?.payment.id],
    queryFn: async () => {
      if (!activePayment?.payment.id) throw new Error("No payment id");
      const targetStoreId = activePayment.payment.store_id || storeId;
      return apiFetch<PaymentCheckResponse>(
        `/stores/${targetStoreId}/payments/${activePayment.payment.id}/check`,
        { method: "POST" }
      );
    },
    enabled: isLiveKhaltiPolling,
    refetchInterval: isLiveKhaltiPolling ? 4000 : false,
    retry: false,
  });

  // Handle verified/terminal responses from POST /payments/{id}/check.
  useEffect(() => {
    const data = paymentStatusQuery.data;
    if (
      !data ||
      !activePayment ||
      data.payment.id !== activePayment.payment.id ||
      activePayment.payment.store_id !== storeId
    ) {
      return;
    }

    setPolledPayment(data.payment);
    setPollDetail(data.detail ?? null);

    if (
      data.status === "verified" &&
      data.invoice &&
      data.invoice.status === "paid" &&
      finalizedPaymentIdRef.current !== data.payment.id
    ) {
      finalizedPaymentIdRef.current = data.payment.id;
      setPolledPayment(null);
      setPollDetail(null);
      handlePaymentFinalizedRef.current(data.invoice, storeId);
    }
  }, [paymentStatusQuery.data, activePayment, storeId]);

  const checkoutMutation = useMutation({
    onMutate: () => storeId,
    mutationFn: async () => {
      const targetStoreId = storeId;
      const invoice = await apiFetch<Invoice>(`/stores/${targetStoreId}/invoices`, {
        method: "POST",
        body: JSON.stringify({
          customer_name: activeSession.customerName.trim() || null,
          discount: canOverrideFinancials ? discountVal.toFixed(2) : "0.00",
          tax_rate:
            canOverrideFinancials && parsedTaxOverride !== null
              ? parsedTaxOverride.toFixed(2)
              : undefined,
          order_type: canPurchase ? activeSession.orderType : "sale",
          payment_method: provider === "cash" ? "cash" : "khalti",
          items: activeSession.cart.map((c) => ({
            product_id: c.product.id,
            qty: c.qty,
            unit_price:
              canOverridePrice &&
              c.customPrice !== undefined &&
              Number.isFinite(c.customPrice) &&
              c.customPrice >= 0
                ? c.customPrice.toFixed(2)
                : undefined,
          })),
          custom_items: canOverridePrice
            ? activeSession.customItems.map((ci) => ({
                name: ci.name,
                qty: ci.qty,
                unit_price: ci.unit_price.toFixed(2),
              }))
            : [],
        }),
      });
      try {
        const payment = await apiFetch<Payment>(`/stores/${targetStoreId}/payments/initiate`, {
          method: "POST",
          body: JSON.stringify({ invoice_id: invoice.id, provider }),
        });
        if (provider === "cash") {
          const verified = await apiFetch<{ payment: Payment; invoice: Invoice }>(
            `/stores/${targetStoreId}/payments/verify`,
            {
              method: "POST",
              body: JSON.stringify({
                provider_ref: payment.provider_ref,
                paid_amount: payment.amount,
                simulate_outcome: "success",
              }),
            }
          );
          return { targetStoreId, finalizedInvoice: verified.invoice, pending: null };
        }
        return { targetStoreId, finalizedInvoice: null, pending: { payment, invoice } };
      } catch (err) {
        await apiFetch(`/stores/${targetStoreId}/invoices/${invoice.id}/cancel-draft`, { method: "POST" }).catch(() => {});
        void queryClient.invalidateQueries({ queryKey: ["invoices", targetStoreId] });
        void queryClient.invalidateQueries({ queryKey: ["products", targetStoreId] });
        throw err;
      }
    },
    onSuccess: (data) => {
      if (data.finalizedInvoice) {
        handlePaymentFinalized(data.finalizedInvoice, data.targetStoreId);
        return;
      }
      if (activeStoreIdRef.current !== data.targetStoreId) return;
      setErrorMsg(null);
      finalizedPaymentIdRef.current = null;
      setPollDetail(null);
      setActivePayment(data.pending);
      setPolledPayment(data.pending?.payment ?? null);
    },
    onError: (err: Error, _vars, targetStoreId) => {
      if (targetStoreId && activeStoreIdRef.current !== targetStoreId) return;
      setErrorMsg(err.message);
    },
  });

  const verifyMutation = useMutation({
    onMutate: () => storeId,
    mutationFn: async (outcome: "success" | "failed" | "timeout") => {
      if (!activePayment) throw new Error("No active payment");
      const targetStoreId = storeId;
      const result = await apiFetch<{ payment: Payment; invoice: Invoice }>(`/stores/${targetStoreId}/payments/verify`, {
        method: "POST",
        body: JSON.stringify({
          provider_ref: activePayment.payment.provider_ref,
          paid_amount: activePayment.payment.amount,
          simulate_outcome: outcome,
        }),
      });
      return { targetStoreId, invoice: result.invoice };
    },
    onSuccess: (data) => {
      handlePaymentFinalizedRef.current(data.invoice, data.targetStoreId);
    },
    onError: (err: Error, _vars, targetStoreId) => {
      if (targetStoreId && activeStoreIdRef.current !== targetStoreId) return;
      setPolledPayment((prev) => {
        const base = prev ?? activePayment?.payment;
        return base ? { ...base, status: "failed" } : prev;
      });
      setPollDetail(err.message);
      setErrorMsg(err.message);
    },
  });

  const retryPaymentMutation = useMutation({
    onMutate: () => storeId,
    mutationFn: async () => {
      if (!activePayment) throw new Error("No active payment");
      const targetStoreId = storeId;
      const payment = await apiFetch<Payment>(`/stores/${targetStoreId}/payments/initiate`, {
        method: "POST",
        body: JSON.stringify({
          invoice_id: activePayment.invoice.id,
          provider: activePayment.payment.provider,
        }),
      });
      return { targetStoreId, payment, invoice: activePayment.invoice };
    },
    onSuccess: ({ targetStoreId, payment, invoice }) => {
      if (activeStoreIdRef.current !== targetStoreId) return;
      finalizedPaymentIdRef.current = null;
      setErrorMsg(null);
      setPollDetail(null);
      setActivePayment({ payment, invoice });
      setPolledPayment(payment);
    },
    onError: (err: Error, _vars, targetStoreId) => {
      if (targetStoreId && activeStoreIdRef.current !== targetStoreId) return;
      setErrorMsg(err.message);
    },
  });

  const cancelPaymentMutation = useMutation({
    onMutate: () => storeId,
    mutationFn: async (invoiceId: string) => {
      const targetStoreId = storeId;
      await apiFetch<Invoice>(`/stores/${targetStoreId}/invoices/${invoiceId}/cancel-draft`, { method: "POST" });
      return { targetStoreId };
    },
    onSuccess: ({ targetStoreId }) => {
      void queryClient.invalidateQueries({ queryKey: ["invoices", targetStoreId] });
      if (activeStoreIdRef.current !== targetStoreId) return;
      setActivePayment(null);
      setPolledPayment(null);
      setPollDetail(null);
      setErrorMsg(null);
    },
    onError: (err: Error, _vars, targetStoreId) => {
      if (targetStoreId && activeStoreIdRef.current !== targetStoreId) return;
      setErrorMsg(err.message);
    },
  });

  const dismissPaymentModal = async (forceCloseOnError = false) => {
    if (!activePayment || cancelPaymentMutation.isPending) return;
    try {
      await cancelPaymentMutation.mutateAsync(activePayment.invoice.id);
    } catch {
      if (forceCloseOnError) {
        setActivePayment(null);
        setPolledPayment(null);
        setPollDetail(null);
        setErrorMsg(null);
      }
    }
  };

  const resolveLiveProduct = (productId: string, fallbackProduct: Product): Product => {
    const fromCurrent = products.find((p) => p.id === productId);
    if (fromCurrent) return fromCurrent;
    const fromUnfiltered = queryClient
      .getQueryData<Product[]>(["products", storeId, ""])
      ?.find((p) => p.id === productId);
    if (fromUnfiltered) return fromUnfiltered;
    return fallbackProduct;
  };

  const addToCart = (product: Product) => {
    setErrorMsg(null);
    updateActiveSession((s) => {
      const existing = s.cart.find((l) => l.product.id === product.id);
      if (existing) {
        if (s.orderType === "sale" && existing.qty >= product.stock_qty) {
          setErrorMsg(`Only ${product.stock_qty} ${product.unit_type} available for ${product.name}`);
          return s;
        }
        return {
          ...s,
          cart: s.cart.map((l) => (l.product.id === product.id ? { ...l, product, qty: l.qty + 1 } : l)),
        };
      }
      if (s.orderType === "sale" && product.stock_qty <= 0) {
        setErrorMsg(`${product.name} is out of stock`);
        return s;
      }
      return { ...s, cart: [...s.cart, { product, qty: 1 }] };
    });
  };

  const adjustQty = (productId: string, delta: number) => {
    setErrorMsg(null);
    updateActiveSession((s) => ({
      ...s,
      cart: s.cart
        .map((l) => {
          if (l.product.id !== productId) return l;
          const next = l.qty + delta;
          if (next <= 0) return null;
          const liveProduct = resolveLiveProduct(productId, l.product);
          if (s.orderType === "sale" && delta > 0) {
            if (next > liveProduct.stock_qty) {
              setErrorMsg(`Only ${liveProduct.stock_qty} ${liveProduct.unit_type} available for ${liveProduct.name}`);
              return { ...l, product: liveProduct };
            }
          }
          return { ...l, product: liveProduct, qty: next };
        })
        .filter((l): l is CartLine => l !== null),
    }));
  };

  const switchOrderType = (nextOrderType: "sale" | "purchase") => {
    if (nextOrderType === "purchase" && !canPurchase) return;
    updateActiveSession((s) => ({
      ...s,
      orderType: nextOrderType,
      cart: s.cart.map((l) => (l.customPrice === undefined ? { ...l, priceInput: undefined } : l)),
    }));
  };

  const handlePriceInputChange = (productId: string, raw: string) => {
    updateActiveSession((s) => ({
      ...s,
      cart: s.cart.map((l) => {
        if (l.product.id !== productId) return l;
        if (raw.trim() === "") {
          return { ...l, priceInput: "", customPrice: undefined };
        }
        const parsed = parseNonNegativeNumber(raw);
        if (parsed !== null) {
          return { ...l, priceInput: raw, customPrice: parsed };
        }
        return l;
      }),
    }));
  };

  const handlePriceInputBlur = (productId: string) => {
    updateActiveSession((s) => ({
      ...s,
      cart: s.cart.map((l) => (l.product.id === productId ? { ...l, priceInput: undefined } : l)),
    }));
  };

  const handleDiscountChange = (raw: string) => {
    const isDiscountError = (msg: string | null) =>
      msg === NEGATIVE_DISCOUNT_ERROR || msg === INVALID_DISCOUNT_ERROR;

    if (raw.trim() === "") {
      setErrorMsg((prev) => (isDiscountError(prev) ? null : prev));
      updateActiveSession((s) => ({ ...s, discount: "" }));
      return;
    }
    const parsed = Number(raw);
    if (!Number.isFinite(parsed)) {
      setErrorMsg(INVALID_DISCOUNT_ERROR);
      updateActiveSession((s) => ({ ...s, discount: "0" }));
      return;
    }
    if (parsed < 0) {
      setErrorMsg(NEGATIVE_DISCOUNT_ERROR);
      updateActiveSession((s) => ({ ...s, discount: "0" }));
      return;
    }
    setErrorMsg((prev) => (isDiscountError(prev) ? null : prev));
    updateActiveSession((s) => ({ ...s, discount: raw }));
  };

  const addCustomItem = (e: React.FormEvent) => {
    e.preventDefault();
    const cleanedName = customName.trim();
    if (!cleanedName) {
      setCustomItemError("Item name is required");
      return;
    }
    const parsedQty = Number(customQty);
    if (!Number.isInteger(parsedQty) || parsedQty < 1) {
      setCustomItemError("Quantity must be a whole number of at least 1");
      return;
    }
    const parsedPrice = Number(customPrice);
    if (customPrice.trim() === "" || !Number.isFinite(parsedPrice) || parsedPrice < 0) {
      setCustomItemError("Unit price must be a valid non-negative number");
      return;
    }
    const item: CustomCartItem = {
      id: `custom-${Date.now()}`,
      name: cleanedName,
      qty: parsedQty,
      unit_price: parsedPrice,
    };
    updateActiveSession((s) => ({ ...s, customItems: [...s.customItems, item] }));
    setCustomName("");
    setCustomQty("1");
    setCustomPrice("");
    setCustomItemError(null);
    setShowCustomModal(false);
  };

  const addNewDraftCart = () => {
    const next = makeEmptySession(sessions.length + 1);
    setSessions((prev) => [...prev, next]);
    setActiveSessionId(next.id);
  };

  const closeDraftCart = (id: string) => {
    if (sessions.length <= 1) return;
    const remaining = sessions.filter((s) => s.id !== id);
    setSessions(remaining);
    if (activeSessionId === id) {
      setActiveSessionId(remaining[0].id);
    }
  };

  const subtotal =
    activeSession.cart.reduce(
      (sum, l) => sum + getEffectiveUnitPrice(l, activeSession.orderType, canOverridePrice) * l.qty,
      0
    ) + activeSession.customItems.reduce((sum, ci) => sum + ci.unit_price * ci.qty, 0);
  const discountVal = canOverrideFinancials
    ? (parseNonNegativeNumber(activeSession.discount) ?? 0)
    : 0;
  const hasCartItems = activeSession.cart.length > 0 || activeSession.customItems.length > 0;
  const discountExceedsSubtotal =
    canOverrideFinancials &&
    hasCartItems &&
    Math.round(discountVal * 100) > Math.round(subtotal * 100);
  const storeTaxRate = Number(activeStore?.tax_rate ?? 0) || 0;
  const isTaxInclusive = Boolean(activeStore?.is_tax_inclusive);
  const taxOverrideResult = canOverrideFinancials
    ? parseTaxRateOverride(activeSession.taxRateOverride ?? "")
    : { value: null, error: null };
  const parsedTaxOverride = taxOverrideResult.value;
  const taxOverrideError = taxOverrideResult.error;
  const effectiveTaxRate =
    parsedTaxOverride !== null ? parsedTaxOverride : activeSession.orderType === "sale" ? storeTaxRate : 0;

  const taxableBase = Math.max(0, Math.round((subtotal - discountVal) * 100) / 100);
  let taxAmount = 0;
  let total = taxableBase;
  if (effectiveTaxRate > 0 && taxableBase > 0) {
    if (isTaxInclusive) {
      const preTax = Math.round((taxableBase / (1 + effectiveTaxRate / 100)) * 100) / 100;
      taxAmount = Math.round((taxableBase - preTax) * 100) / 100;
      total = taxableBase;
    } else {
      taxAmount = Math.round(((taxableBase * effectiveTaxRate) / 100) * 100) / 100;
      total = Math.round((taxableBase + taxAmount) * 100) / 100;
    }
  }
  const currency = activeStore?.currency_code ?? "NPR";

  return (
    <div style={{ display: "grid", gridTemplateColumns: "minmax(0, 1fr)", gap: 14 }}>
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 10 }}>
        <div style={{ display: "flex", gap: 6, flexWrap: "wrap", alignItems: "center" }}>
          {sessions.map((s) => (
            <div
              key={s.id}
              style={{
                display: "flex",
                alignItems: "center",
                gap: 6,
                padding: "6px 12px",
                borderRadius: 10,
                cursor: "pointer",
                background: s.id === activeSession.id ? "var(--primary)" : "var(--surface)",
                color: s.id === activeSession.id ? "var(--primary-foreground)" : "var(--text)",
                border: "1px solid var(--border)",
                fontSize: 13,
                fontWeight: 600,
              }}
              onClick={() => setActiveSessionId(s.id)}
            >
              <span>
                {s.label} ({s.cart.length + s.customItems.length})
              </span>
              {sessions.length > 1 && (
                <X
                  size={13}
                  onClick={(e) => {
                    e.stopPropagation();
                    closeDraftCart(s.id);
                  }}
                />
              )}
            </div>
          ))}
          <button className="btn btn-secondary" style={{ padding: "6px 10px", fontSize: 12 }} onClick={addNewDraftCart}>
            <Plus size={14} /> New Cart
          </button>
        </div>

        <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
          <button
            className={`btn ${activeSession.orderType === "sale" ? "btn-primary" : "btn-secondary"}`}
            onClick={() => switchOrderType("sale")}
          >
            Sales Mode
          </button>
          {canPurchase && (
            <button
              className={`btn ${activeSession.orderType === "purchase" ? "btn-primary" : "btn-secondary"}`}
              onClick={() => switchOrderType("purchase")}
            >
              Purchase Mode
            </button>
          )}
          {canOverridePrice && (
            <button
              className="btn btn-secondary"
              onClick={() => {
                setCustomItemError(null);
                setShowCustomModal(true);
              }}
            >
              + Custom Item
            </button>
          )}
        </div>
      </div>

      <div className="grid-pos">
        <section className="card" style={{ padding: 20 }}>
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 12, marginBottom: 16 }}>
            <div>
              <h2 style={{ margin: 0, fontSize: 18 }}>
                {activeSession.orderType === "sale" ? "Product Catalog (Sale)" : "Restock Catalog (Purchase)"}
              </h2>
              <div style={{ fontSize: 13, color: "var(--text-muted)" }}>
                Click an item to add to {activeSession.label}.
              </div>
            </div>
            <div style={{ position: "relative", flex: "1 1 200px", maxWidth: 260, width: "100%", minWidth: 0 }}>
              <Search size={16} style={{ position: "absolute", left: 11, top: 11, color: "var(--text-muted)" }} />
              <input
                className="input"
                style={{ paddingLeft: 34 }}
                placeholder="Search name, SKU, category..."
                value={search}
                onChange={(e) => setSearch(e.target.value)}
              />
            </div>
          </div>

          {isLoading ? (
            <div style={{ padding: 40, textAlign: "center", color: "var(--text-muted)" }}>Loading catalog...</div>
          ) : products.length === 0 ? (
            <div style={{ padding: 40, textAlign: "center", color: "var(--text-muted)" }}>
              No products yet. Add products from Products & Variants.
            </div>
          ) : (
            <div className="product-grid">
              {products.map((p) => {
                const mono = monogramColors(p.name);
                const out = p.stock_qty <= 0;
                const low = p.stock_qty > 0 && p.stock_qty <= p.low_stock_threshold;
                return (
                  <button
                    key={p.id}
                    type="button"
                    className="product-tile"
                    onClick={() => addToCart(p)}
                    disabled={activeSession.orderType === "sale" && out}
                    style={{ opacity: activeSession.orderType === "sale" && out ? 0.55 : 1 }}
                  >
                    <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8 }}>
                      {safeImageUrl(p.photo_url) ? (
                        <img
                          src={safeImageUrl(p.photo_url)!}
                          alt={p.name}
                          style={{ width: 38, height: 38, borderRadius: 10, objectFit: "cover", flexShrink: 0 }}
                        />
                      ) : (
                        <div className="monogram" style={{ background: mono.bg, color: mono.fg }}>
                          {p.name.slice(0, 2).toUpperCase()}
                        </div>
                      )}
                      <span className={`badge ${out ? "badge-danger" : low ? "badge-warning" : "badge-neutral"}`}>
                        {out ? "Out" : `${p.stock_qty} ${p.unit_type}`}
                      </span>
                    </div>
                    <div style={{ minWidth: 0, overflowWrap: "anywhere" }}>
                      <div style={{ fontWeight: 700, fontSize: 14 }}>{p.name}</div>
                      <div style={{ fontSize: 12, color: "var(--text-muted)" }}>{p.category}</div>
                    </div>
                    <div style={{ fontWeight: 800, fontSize: 15, color: "var(--primary)" }}>
                      {currency}{" "}
                      {activeSession.orderType === "purchase" && Number(p.cost_price) > 0
                        ? Number(p.cost_price).toFixed(2)
                        : Number(p.unit_price).toFixed(2)}
                    </div>
                  </button>
                );
              })}
            </div>
          )}
        </section>

        <aside className="card" style={{ padding: 20, display: "flex", flexDirection: "column", gap: 14 }}>
          <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", flexWrap: "wrap", gap: 8 }}>
            <div style={{ display: "flex", alignItems: "center", gap: 8, fontWeight: 700, fontSize: 16 }}>
              <ShoppingCart size={18} /> {activeSession.label} ({activeSession.orderType.toUpperCase()})
            </div>
            {(activeSession.cart.length > 0 || activeSession.customItems.length > 0) && (
              <button
                className="btn btn-secondary"
                style={{ padding: "5px 10px", fontSize: 12 }}
                onClick={() => updateActiveSession((s) => ({ ...s, cart: [], customItems: [] }))}
              >
                Clear
              </button>
            )}
          </div>

          {errorMsg && (
            <div className="badge badge-danger" style={{ borderRadius: 10, padding: "8px 12px" }}>
              {errorMsg}
            </div>
          )}

          <div style={{ display: "grid", gap: 10, maxHeight: 300, overflowY: "auto" }}>
            {activeSession.cart.length === 0 && activeSession.customItems.length === 0 ? (
              <div style={{ padding: "24px 0", textAlign: "center", color: "var(--text-muted)", fontSize: 13 }}>
                Cart is empty. Select items or add a custom item.
              </div>
            ) : (
              <>
                {activeSession.cart.map((line) => (
                  <div
                    key={line.product.id}
                    style={{
                      display: "grid",
                      gridTemplateColumns: "minmax(0, 1fr)",
                      gap: 6,
                      padding: "8px 10px",
                      background: "var(--surface-subtle)",
                      borderRadius: 10,
                    }}
                  >
                    <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 8 }}>
                      <div style={{ fontWeight: 600, fontSize: 13, minWidth: 0, overflowWrap: "anywhere" }}>{line.product.name}</div>
                      <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
                        <button
                          type="button"
                          className="btn btn-secondary"
                          style={{ padding: "4px 7px" }}
                          aria-label={`Decrease quantity for ${line.product.name}`}
                          onClick={() => adjustQty(line.product.id, -1)}
                        >
                          <Minus size={12} />
                        </button>
                        <span style={{ minWidth: 20, textAlign: "center", fontWeight: 700 }}>{line.qty}</span>
                        <button
                          type="button"
                          className="btn btn-secondary"
                          style={{ padding: "4px 7px" }}
                          aria-label={`Increase quantity for ${line.product.name}`}
                          onClick={() => adjustQty(line.product.id, 1)}
                        >
                          <Plus size={12} />
                        </button>
                        <button
                          type="button"
                          className="btn btn-secondary"
                          style={{ padding: "4px 7px" }}
                          aria-label={`Remove ${line.product.name} from cart`}
                          onClick={() => adjustQty(line.product.id, -line.qty)}
                        >
                          <Trash2 size={12} />
                        </button>
                      </div>
                    </div>
                    <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", fontSize: 12 }}>
                      <span style={{ color: "var(--text-muted)" }}>Unit Price:</span>
                      {canOverridePrice ? (
                        <input
                          type="number"
                          step="0.01"
                          min="0"
                          className="input"
                          aria-label={`Unit price for ${line.product.name}`}
                          style={{ width: 95, padding: "4px 8px", fontSize: 12 }}
                          value={
                            line.priceInput ??
                            String(getEffectiveUnitPrice(line, activeSession.orderType, canOverridePrice))
                          }
                          onChange={(e) => handlePriceInputChange(line.product.id, e.target.value)}
                          onBlur={() => handlePriceInputBlur(line.product.id)}
                        />
                      ) : (
                        <span style={{ fontWeight: 600 }}>
                          {getEffectiveUnitPrice(line, activeSession.orderType, canOverridePrice).toFixed(2)}
                        </span>
                      )}
                    </div>
                  </div>
                ))}

                {activeSession.customItems.map((ci) => (
                  <div
                    key={ci.id}
                    style={{
                      display: "flex",
                      justifyContent: "space-between",
                      alignItems: "center",
                      flexWrap: "wrap",
                      gap: 8,
                      padding: "8px 10px",
                      background: "var(--primary-soft)",
                      borderRadius: 10,
                      fontSize: 13,
                    }}
                  >
                    <div style={{ minWidth: 0, overflowWrap: "anywhere" }}>
                      <strong>{ci.name}</strong> (Custom) · {ci.qty} x {ci.unit_price.toFixed(2)}
                    </div>
                    <button
                      type="button"
                      className="btn btn-secondary"
                      style={{ padding: "4px 7px", flexShrink: 0 }}
                      aria-label={`Remove custom item ${ci.name}`}
                      onClick={() =>
                        updateActiveSession((s) => ({
                          ...s,
                          customItems: s.customItems.filter((x) => x.id !== ci.id),
                        }))
                      }
                    >
                      <Trash2 size={12} />
                    </button>
                  </div>
                ))}
              </>
            )}
          </div>

          <input
            className="input"
            placeholder={activeSession.orderType === "sale" ? "Customer name (optional)" : "Supplier name (optional)"}
            value={activeSession.customerName}
            onChange={(e) => updateActiveSession((s) => ({ ...s, customerName: e.target.value }))}
          />

          <div style={{ display: "grid", gap: 8 }}>
            <div style={{ display: "grid", gridTemplateColumns: "repeat(2, minmax(0, 1fr))", gap: 8 }}>
              <div>
                <label htmlFor="pos-discount-input" style={{ fontSize: 12, color: "var(--text-muted)" }}>
                  Discount ({currency})
                </label>
                <input
                  id="pos-discount-input"
                  className="input"
                  type="number"
                  min="0"
                  step="0.01"
                  disabled={!canOverrideFinancials}
                  value={canOverrideFinancials ? activeSession.discount : "0"}
                  onChange={(e) => handleDiscountChange(e.target.value)}
                />
                {discountExceedsSubtotal && (
                  <div role="alert" style={{ fontSize: 11, color: "var(--danger, #dc2626)", marginTop: 4 }}>
                    Discount cannot exceed subtotal
                  </div>
                )}
              </div>
              <div>
                <label style={{ fontSize: 12, color: "var(--text-muted)" }}>Tax Rate (%)</label>
                <input
                  className="input"
                  type="number"
                  min="0"
                  max="100"
                  step="0.01"
                  aria-label="Cart Tax Rate (%)"
                  disabled={!canOverrideFinancials}
                  placeholder={`Default (${activeSession.orderType === "sale" ? storeTaxRate : 0}%)`}
                  value={canOverrideFinancials ? (activeSession.taxRateOverride ?? "") : ""}
                  onChange={(e) => updateActiveSession((s) => ({ ...s, taxRateOverride: e.target.value }))}
                />
                {taxOverrideError && (
                  <div role="alert" style={{ fontSize: 11, color: "var(--danger, #dc2626)", marginTop: 4 }}>
                    {taxOverrideError}
                  </div>
                )}
              </div>
            </div>
            <div>
              <label style={{ fontSize: 12, color: "var(--text-muted)" }}>Payment Method</label>
              <select
                className="select"
                value={provider}
                onChange={(e) => setProvider(e.target.value as PaymentProvider)}
              >
                <option value="cash">Cash</option>
                <option value="khalti_test">Khalti QR</option>
              </select>
            </div>
          </div>

          <div style={{ borderTop: "1px solid var(--border)", paddingTop: 12, display: "grid", gap: 6, fontSize: 14 }}>
            <div style={{ display: "flex", justifyContent: "space-between", color: "var(--text-muted)" }}>
              <span>Subtotal</span>
              <span>
                {currency} {subtotal.toFixed(2)}
              </span>
            </div>
            {discountVal > 0 && (
              <div style={{ display: "flex", justifyContent: "space-between", color: "var(--text-muted)" }}>
                <span>Discount</span>
                <span>
                  -{currency} {discountVal.toFixed(2)}
                </span>
              </div>
            )}
            {(effectiveTaxRate > 0 || taxAmount > 0) && (
              <div style={{ display: "flex", justifyContent: "space-between", color: "var(--text-muted)" }}>
                <span>
                  Tax ({effectiveTaxRate}%{isTaxInclusive ? ", incl." : ""})
                </span>
                <span>
                  {currency} {taxAmount.toFixed(2)}
                </span>
              </div>
            )}
            <div style={{ display: "flex", justifyContent: "space-between", fontWeight: 800, fontSize: 18 }}>
              <span>Total</span>
              <span>
                {currency} {total.toFixed(2)}
              </span>
            </div>
          </div>

          <button
            className="btn btn-primary"
            style={{ width: "100%", padding: "12px 14px" }}
            disabled={
              !hasCartItems ||
              discountExceedsSubtotal ||
              Boolean(taxOverrideError) ||
              checkoutMutation.isPending
            }
            onClick={() => {
              if (taxOverrideError || discountExceedsSubtotal) return;
              checkoutMutation.mutate();
            }}
          >
            {checkoutMutation.isPending ? "Creating Order..." : `Checkout & Pay (${currency} ${total.toFixed(2)})`}
          </button>
        </aside>
      </div>

      {showCustomModal && (
        <div className="modal-backdrop">
          <form className="modal-card" onSubmit={addCustomItem} noValidate>
            <h3 style={{ marginTop: 0 }}>Add Custom Item</h3>
            {customItemError && (
              <div
                role="alert"
                className="badge badge-danger"
                style={{ borderRadius: 10, padding: "8px 12px", marginBottom: 10, width: "100%" }}
              >
                {customItemError}
              </div>
            )}
            <div style={{ display: "grid", gap: 10 }}>
              <input
                className="input"
                placeholder="Item Name"
                value={customName}
                onChange={(e) => {
                  setCustomName(e.target.value);
                  setCustomItemError(null);
                }}
                required
              />
              <div style={{ display: "grid", gridTemplateColumns: "repeat(2, minmax(0, 1fr))", gap: 10 }}>
                <input
                  className="input"
                  type="number"
                  min="1"
                  placeholder="Qty"
                  value={customQty}
                  onChange={(e) => {
                    setCustomQty(e.target.value);
                    setCustomItemError(null);
                  }}
                  required
                />
                <input
                  className="input"
                  type="number"
                  step="0.01"
                  min="0"
                  placeholder="Unit Price"
                  value={customPrice}
                  onChange={(e) => {
                    setCustomPrice(e.target.value);
                    setCustomItemError(null);
                  }}
                  required
                />
              </div>
              <div style={{ display: "flex", justifyContent: "flex-end", gap: 8, flexWrap: "wrap" }}>
                <button
                  type="button"
                  className="btn btn-secondary"
                  onClick={() => {
                    setCustomItemError(null);
                    setShowCustomModal(false);
                  }}
                >
                  Cancel
                </button>
                <button type="submit" className="btn btn-primary">
                  Add to Cart
                </button>
              </div>
            </div>
          </form>
        </div>
      )}

      {activePayment && (
        <div className="modal-backdrop">
          <div className="modal-card">
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 8, marginBottom: 12 }}>
              <div style={{ display: "flex", alignItems: "center", gap: 8, fontWeight: 700, fontSize: 16 }}>
                {activePayment.payment.provider === "khalti_test" ? (
                  <>
                    <QrCode size={18} /> Pay with Khalti
                  </>
                ) : (
                  <> 
                    <QrCode size={18} /> Verify Payment
                  </>
                )}
              </div>
              <button
                type="button"
                className="btn btn-secondary"
                style={{ padding: 6 }}
                aria-label="Cancel payment"
                disabled={cancelPaymentMutation.isPending || retryPaymentMutation.isPending}
                onClick={() => {
                  const lp = polledPayment ?? activePayment.payment;
                  const isTerminalNonVerified = isTerminalPaymentStatus(lp.status) && lp.status !== "verified";
                  void dismissPaymentModal(isTerminalNonVerified);
                }}
              >
                <X size={16} />
              </button>
            </div>

            {errorMsg && (
              <div className="badge badge-danger" style={{ borderRadius: 10, padding: "8px 12px", marginBottom: 10, width: "100%", overflowWrap: "anywhere" }}>
                {errorMsg}
              </div>
            )}

            <div style={{ textAlign: "center", padding: "10px 0 14px" }}>
              <div style={{ fontSize: 13, color: "var(--text-muted)", marginBottom: 8, overflowWrap: "anywhere" }}>
                Bill #{activePayment.invoice.invoice_number} · {currency} {Number(activePayment.payment.amount).toFixed(2)}
              </div>

              <div>
                {(() => {
                  const lp = polledPayment ?? activePayment.payment;
                  if (lp.checkout_url && safeHttpUrl(lp.checkout_url)) {
                    return (
                      <>
                        <div style={{ display: "inline-block", maxWidth: "100%", padding: 14, background: "#fff", borderRadius: 12, border: "1px solid var(--border)" }}>
                          <QRCodeSVG value={lp.checkout_url} size={170} style={{ maxWidth: "100%", height: "auto", display: "block" }} />
                        </div>
                        <div style={{ marginTop: 10 }}>
                          <a
                            href={safeHttpUrl(lp.checkout_url)!}
                            target="_blank"
                            rel="noopener noreferrer"
                            style={{ fontSize: 13, color: "var(--primary)", textDecoration: "underline", overflowWrap: "anywhere" }}
                          >
                            Open Khalti checkout (HTTPS)
                          </a>
                        </div>
                      </>
                    );
                  }
                  if (lp.qr_payload) {
                    return (
                      <div style={{ display: "inline-block", maxWidth: "100%", padding: 14, background: "#fff", borderRadius: 12, border: "1px solid var(--border)" }}>
                        <QRCodeSVG value={lp.qr_payload} size={170} style={{ maxWidth: "100%", height: "auto", display: "block" }} />
                      </div>
                    );
                  }
                  return null;
                })()}
              </div>

              <div style={{ marginTop: 10, fontSize: 13 }}>
                {(() => {
                  const lp = polledPayment ?? activePayment.payment;
                  const label =
                    lp.status === "verified" ? "Payment successful" :
                    lp.status === "failed" ? "Payment failed" :
                    lp.status === "expired" ? "Payment expired" :
                    "Pending payment";
                  return (
                    <>
                      <span style={{ display: "inline-block", padding: "2px 6px", borderRadius: 4, fontSize: 11, fontWeight: 600 }}>
                        {label}
                      </span>
                      {pollDetail && (lp.status === "failed" || lp.status === "expired") && (
                        <div style={{ marginTop: 6, fontSize: 12, color: "var(--danger, #dc2626)", overflowWrap: "anywhere" }}>
                          {pollDetail}
                        </div>
                      )}
                      {paymentStatusQuery.isError && !isTerminalPaymentStatus(lp.status) && (
                        <div style={{ marginTop: 6, fontSize: 12, color: "var(--text-muted)" }}>
                          Temporary connection issue while checking Khalti. Retrying...
                        </div>
                      )}
                    </>
                  );
                })()}
              </div>
            </div>

            {(() => {
              const lp = polledPayment ?? activePayment.payment;
              const isTerminalNonVerified = isTerminalPaymentStatus(lp.status) && lp.status !== "verified";
              if (isTerminalNonVerified) {
                return (
                  <div style={{ display: "grid", gridTemplateColumns: "minmax(0, 1fr)", gap: 8 }}>
                    <button
                      type="button"
                      className="btn btn-primary"
                      disabled={retryPaymentMutation.isPending || cancelPaymentMutation.isPending}
                      onClick={() => retryPaymentMutation.mutate()}
                    >
                      {retryPaymentMutation.isPending ? "Retrying Payment..." : "Retry Payment"}
                    </button>
                    <button
                      type="button"
                      className="btn btn-secondary"
                      disabled={cancelPaymentMutation.isPending || retryPaymentMutation.isPending}
                      onClick={() => void dismissPaymentModal(true)}
                    >
                      {cancelPaymentMutation.isPending ? "Dismissing..." : "Cancel & Dismiss"}
                    </button>
                  </div>
                );
              }
              if (activeKhaltiCheckoutUrl && activePayment.payment.provider === "khalti_test") {
                return (
                  <div style={{ display: "grid", gridTemplateColumns: "minmax(0, 1fr)", gap: 8 }}>
                    <button
                      className="btn btn-primary"
                      disabled={paymentStatusQuery.isFetching || cancelPaymentMutation.isPending}
                      onClick={() => void paymentStatusQuery.refetch()}
                    >
                      {paymentStatusQuery.isFetching ? "Checking Khalti..." : "Check Payment Status"}
                    </button>
                  </div>
                );
              }
              return (
                <div style={{ display: "grid", gridTemplateColumns: "minmax(0, 1fr)", gap: 8 }}>
                  <button
                    className="btn btn-primary"
                    disabled={verifyMutation.isPending || cancelPaymentMutation.isPending}
                    onClick={() => verifyMutation.mutate("success")}
                  >
                    Confirm Payment & Finalize
                  </button>
                  <button
                    className="btn btn-secondary"
                    disabled={verifyMutation.isPending || cancelPaymentMutation.isPending}
                    onClick={() => verifyMutation.mutate("failed")}
                  >
                    Simulate Failure
                  </button>
                </div>
              );
            })()}
          </div>
        </div>
      )}

      {paidReceipt && (
        <ReceiptModal
          invoice={paidReceipt}
          storeName={activeStore?.store_name ?? "Store"}
          currency={currency}
          onClose={() => setPaidReceipt(null)}
          closeLabel="Done"
          showSuccessBadge
        />
      )}
    </div>
  );
}

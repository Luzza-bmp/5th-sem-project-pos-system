import { describe, expect, it } from "vitest";
import { getOrderStatusBadgeClass } from "./orderStatus";

describe("getOrderStatusBadgeClass", () => {
  it("maps paid, cancelled/voided/refunded, pending, and draft statuses to distinct badge classes", () => {
    expect(getOrderStatusBadgeClass("paid")).toBe("badge-success");
    expect(getOrderStatusBadgeClass("cancelled")).toBe("badge-danger");
    expect(getOrderStatusBadgeClass("voided")).toBe("badge-danger");
    expect(getOrderStatusBadgeClass("refunded")).toBe("badge-danger");
    expect(getOrderStatusBadgeClass("pending")).toBe("badge-warning");
    expect(getOrderStatusBadgeClass("pending_payment")).toBe("badge-warning");
    expect(getOrderStatusBadgeClass("partially_paid")).toBe("badge-warning");
    expect(getOrderStatusBadgeClass("draft")).toBe("badge-neutral");
    expect(getOrderStatusBadgeClass("unknown")).toBe("badge-neutral");
  });
});

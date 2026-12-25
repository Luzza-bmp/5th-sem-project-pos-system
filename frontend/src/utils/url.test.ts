import { describe, expect, it } from "vitest";
import { safeHttpUrl, safeImageUrl } from "./url";

describe("URL safety helpers (BUG-05)", () => {
  it("allows only http:// and https:// in safeHttpUrl", () => {
    expect(safeHttpUrl("https://example.com/file.pdf")).toBe("https://example.com/file.pdf");
    expect(safeHttpUrl("http://localhost:8080/img.png")).toBe("http://localhost:8080/img.png");
    expect(safeHttpUrl("javascript:alert(1)")).toBeNull();
    expect(safeHttpUrl("data:text/html,<script>alert(1)</script>")).toBeNull();
    expect(safeHttpUrl("  ")).toBeNull();
    expect(safeHttpUrl(null)).toBeNull();
  });

  it("allows http(s) and raster base64 data URLs in safeImageUrl while blocking SVG/XSS", () => {
    expect(safeImageUrl("https://cdn.example.com/a.webp")).toBe("https://cdn.example.com/a.webp");
    expect(safeImageUrl("data:image/png;base64,iVBORw0KGgo=")).toBe("data:image/png;base64,iVBORw0KGgo=");
    expect(safeImageUrl("data:image/svg+xml;base64,PHN2Zz4=")).toBeNull();
    expect(safeImageUrl("javascript:alert(1)")).toBeNull();
  });
});

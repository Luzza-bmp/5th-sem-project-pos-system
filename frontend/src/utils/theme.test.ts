import { afterEach, describe, expect, it } from "vitest";
import {
  DEFAULT_THEME_COLOR,
  THEME_STORAGE_KEY,
  applyThemeColor,
  getStoredGuestThemeColor,
  normalizeHexColor,
  setStoredGuestThemeColor,
} from "./theme";

describe("theme utility", () => {
  afterEach(() => {
    localStorage.clear();
    document.documentElement.style.removeProperty("--primary");
    document.documentElement.style.removeProperty("--primary-hover");
    document.documentElement.style.removeProperty("--primary-soft");
    document.documentElement.style.removeProperty("--primary-focus");
  });

  it("normalizes valid hex colors to uppercase and falls back to default", () => {
    expect(normalizeHexColor(" #1e88e5 ")).toBe("#1E88E5");
    expect(normalizeHexColor("invalid")).toBe(DEFAULT_THEME_COLOR);
    expect(normalizeHexColor(null)).toBe(DEFAULT_THEME_COLOR);
  });

  it("applies all four CSS custom properties on documentElement", () => {
    applyThemeColor("#1e88e5");

    const style = document.documentElement.style;
    expect(style.getPropertyValue("--primary")).toBe("#1E88E5");
    expect(style.getPropertyValue("--primary-hover")).toBe("#1A74C3");
    expect(style.getPropertyValue("--primary-soft")).toBe("rgba(30, 136, 229, 0.12)");
    expect(style.getPropertyValue("--primary-focus")).toBe("rgba(30, 136, 229, 0.18)");
  });

  it("reads and persists guest theme color in localStorage", () => {
    expect(getStoredGuestThemeColor()).toBe(DEFAULT_THEME_COLOR);

    setStoredGuestThemeColor("#2e7d32");
    expect(localStorage.getItem(THEME_STORAGE_KEY)).toBe("#2E7D32");
    expect(getStoredGuestThemeColor()).toBe("#2E7D32");
  });
});

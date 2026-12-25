export const DEFAULT_THEME_COLOR = "#D81B60";
export const THEME_STORAGE_KEY = "pasaley_theme_color";

export const THEME_PRESETS = [
  { label: "Pink", value: "#D81B60" },
  { label: "Blue", value: "#1E88E5" },
  { label: "Green", value: "#2E7D32" },
  { label: "Violet", value: "#8E24AA" },
  { label: "Teal", value: "#00897B" },
] as const;

/** Normalize a 6-digit hex color to uppercase #RRGGBB, falling back to DEFAULT_THEME_COLOR. */
export function normalizeHexColor(hex?: string | null): string {
  const trimmed = hex?.trim() ?? "";
  if (/^#[0-9A-Fa-f]{6}$/.test(trimmed)) {
    return trimmed.toUpperCase();
  }
  return DEFAULT_THEME_COLOR;
}

function toHexByte(value: number): string {
  return Math.max(0, Math.min(255, Math.round(value)))
    .toString(16)
    .padStart(2, "0")
    .toUpperCase();
}

/** Apply primary, hover, soft, and focus CSS theme variables to the document root. */
export function applyThemeColor(hex?: string | null): void {
  const primary = normalizeHexColor(hex);
  const r = parseInt(primary.slice(1, 3), 16);
  const g = parseInt(primary.slice(3, 5), 16);
  const b = parseInt(primary.slice(5, 7), 16);

  const hover = `#${toHexByte(r * 0.85)}${toHexByte(g * 0.85)}${toHexByte(b * 0.85)}`;
  const soft = `rgba(${r}, ${g}, ${b}, 0.12)`;
  const focus = `rgba(${r}, ${g}, ${b}, 0.18)`;

  const rootStyle = document.documentElement.style;
  rootStyle.setProperty("--primary", primary);
  rootStyle.setProperty("--primary-hover", hover);
  rootStyle.setProperty("--primary-soft", soft);
  rootStyle.setProperty("--primary-focus", focus);
}

/** Read the persisted guest theme color from localStorage safely. */
export function getStoredGuestThemeColor(): string {
  try {
    return normalizeHexColor(localStorage.getItem(THEME_STORAGE_KEY));
  } catch {
    return DEFAULT_THEME_COLOR;
  }
}

/** Persist a normalized guest theme color to localStorage safely. */
export function setStoredGuestThemeColor(hex: string): void {
  try {
    localStorage.setItem(THEME_STORAGE_KEY, normalizeHexColor(hex));
  } catch {
    // Ignore storage errors in restricted environments
  }
}

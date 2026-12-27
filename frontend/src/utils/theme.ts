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

/** Compute WCAG 2.1 relative luminance (0..1) for a hex color. */
function srgbChannelToLinear(channel255: number): number {
  const c = channel255 / 255;
  return c <= 0.03928 ? c / 12.92 : Math.pow((c + 0.055) / 1.055, 2.4);
}

/** Compute WCAG 2.1 relative luminance (0..1) for a hex color. */
export function getRelativeLuminance(hex?: string | null): number {
  const normalized = normalizeHexColor(hex);
  const r = parseInt(normalized.slice(1, 3), 16);
  const g = parseInt(normalized.slice(3, 5), 16);
  const b = parseInt(normalized.slice(5, 7), 16);
  return (
    0.2126 * srgbChannelToLinear(r) +
    0.7152 * srgbChannelToLinear(g) +
    0.0722 * srgbChannelToLinear(b)
  );
}

/** Return dark or light foreground text color for legible contrast on a primary background. */
export function getContrastTextColor(hex?: string | null): "#18181B" | "#FFFFFF" {
  return getRelativeLuminance(hex) > 0.45 ? "#18181B" : "#FFFFFF";
}

/** Apply primary, hover, soft, focus, and foreground CSS theme variables to the document root. */
export function applyThemeColor(hex?: string | null): void {
  const primary = normalizeHexColor(hex);
  const r = parseInt(primary.slice(1, 3), 16);
  const g = parseInt(primary.slice(3, 5), 16);
  const b = parseInt(primary.slice(5, 7), 16);

  const hover = `#${toHexByte(r * 0.85)}${toHexByte(g * 0.85)}${toHexByte(b * 0.85)}`;
  const soft = `rgba(${r}, ${g}, ${b}, 0.12)`;
  const focus = `rgba(${r}, ${g}, ${b}, 0.18)`;
  const foreground = getContrastTextColor(primary);

  const rootStyle = document.documentElement.style;
  rootStyle.setProperty("--primary", primary);
  rootStyle.setProperty("--primary-hover", hover);
  rootStyle.setProperty("--primary-soft", soft);
  rootStyle.setProperty("--primary-focus", focus);
  rootStyle.setProperty("--primary-foreground", foreground);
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

const SAFE_DATA_IMAGE_RE = /^data:image\/(png|jpeg|jpg|webp|gif);base64,[A-Za-z0-9+/=\s]+$/i;

/**
 * Return the trimmed URL when it uses http:// or https:// with a valid host, else null.
 */
export function safeHttpUrl(url?: string | null): string | null {
  if (!url) return null;
  const trimmed = url.trim();
  if (!trimmed) return null;
  try {
    const parsed = new URL(trimmed);
    if ((parsed.protocol === "http:" || parsed.protocol === "https:") && parsed.host) {
      return trimmed;
    }
  } catch {
    return null;
  }
  return null;
}

/**
 * Return the trimmed URL when it is a safe http(s) URL or a raster base64 data:image/* URL.
 */
export function safeImageUrl(url?: string | null): string | null {
  if (!url) return null;
  const trimmed = url.trim();
  if (!trimmed) return null;
  if (trimmed.toLowerCase().startsWith("data:")) {
    return SAFE_DATA_IMAGE_RE.test(trimmed) ? trimmed : null;
  }
  return safeHttpUrl(trimmed);
}

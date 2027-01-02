/// <reference types="vite/client" />
import { describe, expect, it } from "vitest";

const tsxModules = import.meta.glob("./**/*.tsx", {
  query: "?raw",
  import: "default",
  eager: true,
}) as Record<string, string>;

describe("Accessibility invariants", () => {
  it("ensures every icon-only <button> in frontend/src has an aria-label", () => {
    const violations: string[] = [];

    for (const [filePath, text] of Object.entries(tsxModules)) {
      if (filePath.includes(".test.")) continue;
      let pos = 0;
      while (true) {
        const idx = text.indexOf("<button", pos);
        if (idx === -1) break;
        let i = idx + 7;
        let brace = 0;
        let inStr: string | null = null;
        while (i < text.length) {
          const ch = text[i];
          if (inStr) {
            if (ch === "\\") {
              i += 2;
              continue;
            }
            if (ch === inStr) inStr = null;
          } else {
            if (ch === '"' || ch === "'" || ch === "`") {
              inStr = ch;
            } else if (ch === "{") {
              brace += 1;
            } else if (ch === "}") {
              brace -= 1;
            } else if (ch === ">" && brace === 0) {
              break;
            }
          }
          i += 1;
        }
        const openTag = text.slice(idx, i + 1);
        const closeIdx = text.indexOf("</button>", i + 1);
        if (closeIdx === -1) break;
        const body = text.slice(i + 1, closeIdx);
        const withoutIcons = body.replace(/<[A-Z][A-Za-z0-9]*\b[^/]*?\/>/g, "").trim();
        if (!withoutIcons && !/\baria-label\s*=/.test(openTag)) {
          const line = text.slice(0, idx).split("\n").length;
          violations.push(`${filePath}:${line}`);
        }
        pos = closeIdx + 9;
      }
    }

    expect(Object.keys(tsxModules).length).toBeGreaterThan(0);
    expect(violations).toEqual([]);
  });
});

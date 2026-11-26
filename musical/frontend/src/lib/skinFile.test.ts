import { afterEach, describe, expect, it } from "vitest";

import { SKIN_COLOR_KEYS, type SkinColors } from "./api/customSkins";
import { parseSkinFile, serializeSkinFile, skinFileName, SKIN_FILE_TYPE, type SkinFile } from "./skinFile";






function fullColors(): SkinColors {
  return {
    "bg-base": "#1D1E18",
    "bg-panel": "#242520",
    "bg-elevated": "#2E2F27",
    "bg-inset": "#161711",
    "border-subtle": "#34352B",
    "border-strong": "#4A493E",
    "text-primary": "#F4F4EE",
    "text-secondary": "#A6A499",
    "text-dim": "#75715E",
    accent: "#FFD866",
    "accent-soft": "#383115",
    ok: "#A6E22E",
    warn: "#FD971F",
    err: "#F92672",
    "err-soft": "#F926721F",
    info: "#66D9EF",
  };
}

describe("skinFile", () => {
  afterEach(() => {
    document.querySelectorAll("a[data-skin-file-download]").forEach((el) => el.remove());
  });

  it("serialize and 16 key;round-trip after 16 (contain err-soft 8 position)", () => {
    const file = serializeSkinFile({ name: " Ember ", base_skin: "terminal", colors: fullColors() });
    expect(file.type).toBe(SKIN_FILE_TYPE);
    expect(file.version).toBe(1);
    expect(file.name).toBe("Ember");
    const parsed = parseSkinFile(JSON.stringify(file));
    expect(parsed.kind).toBe("ok");
    if (parsed.kind !== "ok") return;
    expect(parsed.file.name).toBe("Ember");
    expect(parsed.file.base_skin).toBe("terminal");
    for (const key of SKIN_COLOR_KEYS) {
      expect(parsed.file.colors[key]).toBe(fullColors()[key]);
    }
    expect(parsed.file.colors["err-soft"]).toBe("#F926721F");
  });

  it("invalid JSON text -> parse_error", () => {
    expect(parseSkinFile("{not json").kind).toBe("parse_error");
    expect(parseSkinFile("").kind).toBe("parse_error");
  });

  it("type / missing colors / -> not_a_skin", () => {
    const base = serializeSkinFile({ name: "x", base_skin: null, colors: fullColors() });
    expect(parseSkinFile(JSON.stringify({ ...base, type: "other" })).kind).toBe("not_a_skin");
    const noColors = JSON.parse(JSON.stringify(base)) as Record<string, unknown>;
    delete noColors.colors;
    expect(parseSkinFile(JSON.stringify(noColors)).kind).toBe("not_a_skin");
    expect(parseSkinFile(JSON.stringify([1])).kind).toBe("not_a_skin");
  });

  it("colors (/)-> not_a_skin", () => {
    const file = serializeSkinFile({ name: "x", base_skin: null, colors: fullColors() });
    const missing = { ...file, colors: { ...fullColors() } } as SkinFile;
    delete (missing.colors as Record<string, string>)["accent"];
    expect(parseSkinFile(JSON.stringify(missing)).kind).toBe("not_a_skin");
    const extra = { ...file, colors: { ...fullColors(), extra: "#000000" } };
    expect(parseSkinFile(JSON.stringify(extra)).kind).toBe("not_a_skin");
  });

  it("version -> version_too_new", () => {
    const file = { ...serializeSkinFile({ name: "x", base_skin: null, colors: fullColors() }), version: 2 };
    const result = parseSkinFile(JSON.stringify(file));
    expect(result).toEqual({ kind: "version_too_new", version: 2 });
  });

  it("decline:ok pass through, error", () => {
    const file = serializeSkinFile({ name: "x", base_skin: null, colors: { ...fullColors(), accent: "orange" } });
    const result = parseSkinFile(JSON.stringify(file));
    expect(result.kind).toBe("ok");
    if (result.kind !== "ok") return;
    expect(result.file.colors.accent).toBe("orange");
  });

  it("ignores unknown top-level keys for forward compatibility", () => {
    const file = { ...serializeSkinFile({ name: "x", base_skin: null, colors: fullColors() }), futureField: true };
    const result = parseSkinFile(JSON.stringify(file));
    expect(result.kind).toBe("ok");
  });

  it("skinFileName the file replace -, empty skin", () => {
    expect(skinFileName("My Paper")).toBe("My-Paper.skin.json");
    expect(skinFileName("a/b\\c:d")).toBe("a-b-c-d.skin.json");
    expect(skinFileName("   ")).toBe("skin.skin.json");
  });
});

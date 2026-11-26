import { beforeEach, describe, expect, it } from "vitest";

import type { SkinColors } from "./api/customSkins";
import { stashImportDraft, takeImportDraft } from "./skinImportDraft";




const COLORS: SkinColors = {
  "bg-base": "#111111",
  "bg-panel": "#222222",
  "bg-elevated": "#333333",
  "bg-inset": "#0a0a0a",
  "border-subtle": "#444444",
  "border-strong": "#555555",
  "text-primary": "#eeeeee",
  "text-secondary": "#999999",
  "text-dim": "#666666",
  accent: "#61afef",
  "accent-soft": "#26344a",
  ok: "#98c379",
  warn: "#e5c07b",
  err: "#e06c75",
  "err-soft": "#e06c751f",
  info: "#c678dd",
};

describe("skinImportDraft", () => {
  beforeEach(() => {
    sessionStorage.clear();
  });

  it("returns a staged draft once and then clears it", () => {
    stashImportDraft({ name: "Imported", base_skin: "paper", colors: COLORS });
    const first = takeImportDraft();
    expect(first?.name).toBe("Imported");
    expect(first?.base_skin).toBe("paper");
    expect(first?.colors.accent).toBe("#61afef");
    expect(takeImportDraft()).toBeNull();
  });

  it("without draft return null", () => {
    expect(takeImportDraft()).toBeNull();
  });

  it("(colors missing) return null", () => {
    sessionStorage.setItem("conductor.skin.importDraft", JSON.stringify({ name: "broken" }));
    expect(takeImportDraft()).toBeNull();
    expect(takeImportDraft()).toBeNull();
  });
});

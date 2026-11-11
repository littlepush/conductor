import { beforeEach, describe, expect, it } from "vitest";

import type { SkinColors } from "./api/customSkins";
import { stashImportDraft, takeImportDraft } from "./skinImportDraft";

// 导入草稿交接站的单元测试（musical Issue #123 方案 §4.5.3）：暂存后取走
// 即清（一次性）；无草稿 / 形态不符返回 null。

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

  it("暂存 -> 取走拿到草稿，且读后即清（一次性）", () => {
    stashImportDraft({ name: "Imported", base_skin: "paper", colors: COLORS });
    const first = takeImportDraft();
    expect(first?.name).toBe("Imported");
    expect(first?.base_skin).toBe("paper");
    expect(first?.colors.accent).toBe("#61afef");
    expect(takeImportDraft()).toBeNull();
  });

  it("无草稿返回 null", () => {
    expect(takeImportDraft()).toBeNull();
  });

  it("草稿形态不符（colors 缺失）返回 null 且不残留", () => {
    sessionStorage.setItem("conductor.skin.importDraft", JSON.stringify({ name: "broken" }));
    expect(takeImportDraft()).toBeNull();
    expect(takeImportDraft()).toBeNull();
  });
});

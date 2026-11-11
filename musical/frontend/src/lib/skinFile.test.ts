import { afterEach, describe, expect, it } from "vitest";

import { SKIN_COLOR_KEYS, type SkinColors } from "./api/customSkins";
import { parseSkinFile, serializeSkinFile, skinFileName, SKIN_FILE_TYPE, type SkinFile } from "./skinFile";

// 皮肤文件序列化 / 解析的单元测试（musical Issue #123 方案 §4.5）：
// 导出 -> 导入 round-trip 16 值一致（含 8 位 hex 的 err-soft）；三道识别
// （解析失败 / 不是皮肤文件 / 版本过新）各有可读结果；顶层未知键忽略；
// colors 键集不符拒绝、单值非法透传给编辑器字段错误态。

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

  it("serialize 带识别字段与 16 键；round-trip 后 16 值一致（含 err-soft 8 位）", () => {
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

  it("非法 JSON 文本 -> parse_error", () => {
    expect(parseSkinFile("{not json").kind).toBe("parse_error");
    expect(parseSkinFile("").kind).toBe("parse_error");
  });

  it("type 不符 / 缺 colors / 非对象 -> not_a_skin", () => {
    const base = serializeSkinFile({ name: "x", base_skin: null, colors: fullColors() });
    expect(parseSkinFile(JSON.stringify({ ...base, type: "other" })).kind).toBe("not_a_skin");
    const noColors = JSON.parse(JSON.stringify(base)) as Record<string, unknown>;
    delete noColors.colors;
    expect(parseSkinFile(JSON.stringify(noColors)).kind).toBe("not_a_skin");
    expect(parseSkinFile(JSON.stringify([1])).kind).toBe("not_a_skin");
  });

  it("colors 键集不符（缺键 / 多键）-> not_a_skin", () => {
    const file = serializeSkinFile({ name: "x", base_skin: null, colors: fullColors() });
    const missing = { ...file, colors: { ...fullColors() } } as SkinFile;
    delete (missing.colors as Record<string, string>)["accent"];
    expect(parseSkinFile(JSON.stringify(missing)).kind).toBe("not_a_skin");
    const extra = { ...file, colors: { ...fullColors(), extra: "#000000" } };
    expect(parseSkinFile(JSON.stringify(extra)).kind).toBe("not_a_skin");
  });

  it("version 大于支持值 -> version_too_new 并带版本号", () => {
    const file = { ...serializeSkinFile({ name: "x", base_skin: null, colors: fullColors() }), version: 2 };
    const result = parseSkinFile(JSON.stringify(file));
    expect(result).toEqual({ kind: "version_too_new", version: 2 });
  });

  it("单值非法不整份拒绝：ok 透传，由编辑器字段错误态拦截", () => {
    const file = serializeSkinFile({ name: "x", base_skin: null, colors: { ...fullColors(), accent: "orange" } });
    const result = parseSkinFile(JSON.stringify(file));
    expect(result.kind).toBe("ok");
    if (result.kind !== "ok") return;
    expect(result.file.colors.accent).toBe("orange");
  });

  it("顶层未知键忽略（向前兼容）", () => {
    const file = { ...serializeSkinFile({ name: "x", base_skin: null, colors: fullColors() }), futureField: true };
    const result = parseSkinFile(JSON.stringify(file));
    expect(result.kind).toBe("ok");
  });

  it("skinFileName 把文件系统非法字符替换为 -，空名落回 skin", () => {
    expect(skinFileName("My Paper")).toBe("My-Paper.skin.json");
    expect(skinFileName("a/b\\c:d")).toBe("a-b-c-d.skin.json");
    expect(skinFileName("   ")).toBe("skin.skin.json");
  });
});

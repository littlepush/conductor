// parseUnifiedDiff 测试：@@ 头、+/- 行、+++ / --- 文件头归 header、空文本。

import { describe, expect, it } from "vitest";

import { coerceDiffText, parseUnifiedDiff } from "./diff";

describe("parseUnifiedDiff", () => {
  it("分类 header/add/remove/context", () => {
    const lines = parseUnifiedDiff(
      ["@@ -1,3 +1,3 @@", " context", "+added", "-removed", "+++ b/file.ts", "--- a/file.ts", ""].join("\n"),
    );
    expect(lines.map((line) => line.kind)).toEqual([
      "header",
      "context",
      "add",
      "remove",
      "header",
      "header",
      "context",
    ]);
    expect(lines[2].text).toBe("+added");
    expect(lines[6].text).toBe("");
  });

  it("空文本返回空数组", () => {
    expect(parseUnifiedDiff("")).toEqual([]);
  });

  it("保留原始行文本（含首字符）", () => {
    const [line] = parseUnifiedDiff("+ hello");
    expect(line).toEqual({ kind: "add", text: "+ hello" });
  });
});

describe("coerceDiffText", () => {
  it("zcode JSON 信封：取 display.structuredPatch[].lines", () => {
    const envelope = JSON.stringify({
      success: true,
      display: {
        kind: "file_diff",
        structuredPatch: [
          { oldStart: 1, oldLines: 3, newStart: 1, newLines: 3, lines: [" context", "- old", "+ new"] },
        ],
      },
    });
    expect(coerceDiffText(envelope)).toBe(" context\n- old\n+ new");
  });

  it("普通统一 diff 文本原样返回", () => {
    const text = "@@ -1 +1 @@\n- a\n+ b";
    expect(coerceDiffText(text)).toBe(text);
  });

  it("JSON 但无 structuredPatch → 原样返回", () => {
    const raw = JSON.stringify({ success: true, content: "done" });
    expect(coerceDiffText(raw)).toBe(raw);
  });

  it("坏 JSON 回退原文", () => {
    expect(coerceDiffText("{not json")).toBe("{not json");
  });
});

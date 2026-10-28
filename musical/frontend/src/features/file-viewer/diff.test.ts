// parseUnifiedDiff 测试：@@ 头、+/- 行、+++ / --- 文件头归 header、空文本。

import { describe, expect, it } from "vitest";

import { parseUnifiedDiff } from "./diff";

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



import { describe, expect, it } from "vitest";

import { coerceDiffText, parseUnifiedDiff } from "./diff";

describe("parseUnifiedDiff", () => {
  it("classifies header, added, removed, and context lines", () => {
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

  it("empty text return empty array", () => {
    expect(parseUnifiedDiff("")).toEqual([]);
  });

  it("preserve text ()", () => {
    const [line] = parseUnifiedDiff("+ hello");
    expect(line).toEqual({ kind: "add", text: "+ hello" });
  });
});

describe("coerceDiffText", () => {
  it("zcode JSON get display.structuredPatch[].lines", () => {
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

  it("diff text unchanged return", () => {
    const text = "@@ -1 +1 @@\n- a\n+ b";
    expect(coerceDiffText(text)).toBe(text);
  });

  it("JSON without structuredPatch → unchanged return", () => {
    const raw = JSON.stringify({ success: true, content: "done" });
    expect(coerceDiffText(raw)).toBe(raw);
  });

  it("invalid JSON", () => {
    expect(coerceDiffText("{not json")).toBe("{not json");
  });
});

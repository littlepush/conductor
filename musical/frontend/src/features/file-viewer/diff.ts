// 统一 diff 的展示解析（文件查看抽屉 DIFF 页签，navigation.md：编辑类 tool_call
// 进入，展示 before/after diff）。tool_call content 是统一 diff 文本（+/- 行，
// 可能带 @@ 头）。解析成行列表交给渲染层着色，不做语义合并——展示原文即可。

export type DiffLineKind = "header" | "add" | "remove" | "context";

export interface DiffLine {
  kind: DiffLineKind;
  /** 原始行文本（含首字符 +/- / 空格） */
  text: string;
}

/**
 * 解析统一 diff 文本：@@ 头 → header；+ 行（非 +++）→ add；- 行（非 ---）→
 * remove；其余 → context。空文本返回空数组。
 */
export function parseUnifiedDiff(text: string): DiffLine[] {
  if (!text) {
    return [];
  }
  return text.split("\n").map((line): DiffLine => {
    if (line.startsWith("@@")) {
      return { kind: "header", text: line };
    }
    if (line.startsWith("+++") || line.startsWith("---")) {
      return { kind: "header", text: line };
    }
    if (line.startsWith("+")) {
      return { kind: "add", text: line };
    }
    if (line.startsWith("-")) {
      return { kind: "remove", text: line };
    }
    return { kind: "context", text: line };
  });
}

/**
 * 把 tool_call content 提取出的文本规整成可展示的 diff 文本：
 * 有的 provider（zcode）把 diff 包在 JSON 信封里（display.structuredPatch[].lines，
 * 行间已带 +/- 前缀）——能解析就取 patch 行，否则原样返回（opencode 等直接给
 * 统一 diff 文本）。解析失败一律回退原文，抽屉只展示、不做语义合并。
 */
export function coerceDiffText(raw: string): string {
  if (!raw || !raw.trimStart().startsWith("{")) {
    return raw;
  }
  try {
    const parsed = JSON.parse(raw) as {
      display?: { structuredPatch?: { lines?: unknown }[] };
    };
    const patches = parsed?.display?.structuredPatch;
    if (!Array.isArray(patches)) {
      return raw;
    }
    const lines: string[] = [];
    for (const patch of patches) {
      if (Array.isArray(patch?.lines)) {
        for (const line of patch.lines) {
          if (typeof line === "string") {
            lines.push(line);
          }
        }
      }
    }
    return lines.length > 0 ? lines.join("\n") : raw;
  } catch {
    return raw;
  }
}

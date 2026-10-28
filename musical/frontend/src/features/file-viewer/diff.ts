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

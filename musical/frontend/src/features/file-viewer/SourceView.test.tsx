// SourceView 行号槽与正文行数一致性测试（2026-11-05 用户反馈：行号数到
// 中途消失、与实际行数对不上——文件混入裸 \r / \r\n 断行时，浏览器 pre
// 把 \r 也换行渲染，而 split("\n") 数不出来，行号槽按 \n 计数偏少）。
import { render } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

// jsdom 缺 ResizeObserver：ScrollViewport 挂载时需要，桩成空实现
vi.stubGlobal(
  "ResizeObserver",
  class {
    observe() {}
    unobserve() {}
    disconnect() {}
  },
);

import { SourceView } from "./FileViewerDrawer";

function gutterNumbers(container: HTMLElement): number[] {
  const gutter = container.querySelector('[class*="codeGutter"]');
  return (gutter?.textContent ?? "").split("\n").map(Number);
}

describe("SourceView 行号槽", () => {
  it("纯 \\n 断行：行号与行数一致", () => {
    const { container } = render(<SourceView name="a.sh" content={"one\ntwo\nthree"} />);
    expect(gutterNumbers(container)).toEqual([1, 2, 3]);
  });

  it("混入裸 \\r：按渲染行数给行号（修复回归）", () => {
    // 前两行 \n 断行，后两行裸 \r 断行——浏览器渲染 4 行，行号必须到 4
    const { container } = render(<SourceView name="a.sh" content={"one\ntwo\rthree\rfour"} />);
    expect(gutterNumbers(container)).toEqual([1, 2, 3, 4]);
  });

  it("混入 \\r\\n：按渲染行数给行号", () => {
    const { container } = render(<SourceView name="a.sh" content={"one\r\ntwo\r\nthree"} />);
    expect(gutterNumbers(container)).toEqual([1, 2, 3]);
  });

  it("归一后正文与行号同源：正文不再含 \\r", () => {
    const { container } = render(<SourceView name="a.sh" content={"one\rtwo"} />);
    const body = container.querySelector('[class*="codeBody"]');
    expect(body?.textContent).toBe("one\ntwo");
    expect(gutterNumbers(container)).toEqual([1, 2]);
  });
});

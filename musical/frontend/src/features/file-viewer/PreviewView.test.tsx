// 文件查看抽屉 PREVIEW 渲染测试（2026-11-06 用户反馈修复：表格塌成竖线原文、
// mermaid 不渲染）：
// - GFM 表格出 <table> 元素（remark-gfm 接入的回归断言）；
// - ```mermaid``` 围栏走 MermaidDiagram（jsdom 渲染不了 → 回退原文代码块）；
// - 语言围栏走 highlight.js（token span）；
// - 行内代码 / 无语言围栏与消息区同一套分流。

import { render } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

// mermaid 在 jsdom 里渲染不了（无布局），mock 成拒绝，走回退分支
vi.mock("mermaid", () => ({
  default: {
    initialize: vi.fn(),
    render: vi.fn().mockRejectedValue(new Error("no layout in jsdom")),
  },
}));

// jsdom 缺 ResizeObserver：代码块滚动容器挂载时需要，桩成空实现
vi.stubGlobal(
  "ResizeObserver",
  class {
    observe() {}
    unobserve() {}
    disconnect() {}
  },
);

import { MarkdownPreview } from "./FileViewerDrawer";

describe("MarkdownPreview 抽屉 PREVIEW", () => {
  it("GFM 表格出 table 元素（2026-11-06 修复回归：原先塌成竖线原文）", () => {
    const text = "| 包 | 文件 |\n| --- | --- |\n| conductor | src/routes/providers.ts |";
    const { container } = render(<MarkdownPreview text={text} />);
    expect(container.querySelector("table")).not.toBeNull();
    expect(container.querySelectorAll("th, td")).toHaveLength(4);
    expect(container.textContent).toContain("src/routes/providers.ts");
    // 不再把表格塌成带竖线的段落文本
    expect(container.querySelector("p")?.textContent ?? "").not.toContain("|");
  });

  it("语言围栏走 highlight.js（token span），与消息区同一套分流", () => {
    const text = "```python\nx = 1\n```";
    const { container } = render(<MarkdownPreview text={text} />);
    const block = container.querySelector("pre code");
    expect(block).not.toBeNull();
    expect(block?.querySelector("span")).not.toBeNull();
    expect(block?.textContent).toContain("x = 1");
  });

  it("mermaid 围栏走图渲染，jsdom 失败回退原文代码块 + 错误提示", async () => {
    const text = "```mermaid\nflowchart TD\n  A --> B\n```";
    const { container } = render(<MarkdownPreview text={text} />);
    await vi.waitFor(() => {
      expect(container.textContent).toContain("Failed to parse the mermaid diagram");
    });
    expect(container.textContent).toContain("flowchart TD");
    // 不渲染成普通高亮代码块（分流正确）
    expect(container.querySelector("pre code span")).toBeNull();
  });

  it("无语言围栏保持 pre > code 纯文本（S2.8 基线形态不漂移）", () => {
    const text = "```\n$ uv sync\n$ uv run podium serve\n```";
    const { container } = render(<MarkdownPreview text={text} />);
    const block = container.querySelector("pre code");
    expect(block?.textContent).toBe("$ uv sync\n$ uv run podium serve\n");
    expect(block?.querySelector("span")).toBeNull();
  });

  it("标题 / 列表 / 行内元素照常渲染（基础 markdown 不回归）", () => {
    const text = "# 大标题\n\n- **podium** — 服务端\n- `uv sync` 安装";
    const { container } = render(<MarkdownPreview text={text} />);
    expect(container.querySelector("h1")?.textContent).toBe("大标题");
    expect(container.querySelectorAll("li")).toHaveLength(2);
    expect(container.querySelector("strong")?.textContent).toBe("podium");
  });
});

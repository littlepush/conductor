// 消息区 markdown 渲染测试（2026-11-03 用户反馈）：
// - 基础 markdown：粗体 / 列表 / GFM 表格正常出元素；
// - 单段纯文本渲染为单个 <p>（与原纯文本逐像素一致，像素对比不漂移）；
// - 围栏代码块走 highlight.js（token 类 span）；
// - ```mermaid``` 围栏走 MermaidDiagram（jsdom 渲染不了 → 回退原文代码块 +
//   错误提示，断言回退形态完整）。

import { fireEvent, render, screen } from "@testing-library/react";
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

import { Markdown } from "./Markdown";

describe("Markdown 消息渲染", () => {
  it("单段纯文本渲染为单个 p，无多余包装（像素安全）", () => {
    const { container } = render(<Markdown text="只有一段话" />);
    const body = container.firstElementChild!;
    expect(body.children).toHaveLength(1);
    expect(body.children[0].tagName).toBe("P");
    expect(body.textContent).toBe("只有一段话");
  });

  it("粗体 / 列表 / GFM 表格出对应元素", () => {
    const text = "**重点**\n\n- 甲\n- 乙\n\n| 列A | 列B |\n| --- | --- |\n| 1 | 2 |";
    const { container } = render(<Markdown text={text} />);
    expect(container.querySelector("strong")?.textContent).toBe("重点");
    expect(container.querySelectorAll("li")).toHaveLength(2);
    expect(container.querySelectorAll("table th, table td")).toHaveLength(4);
  });

  it("wraps GFM tables in the horizontal scroller so wide tables do not widen the message body (Issue #277 item 8)", () => {
    const text = "| col A | col B |\n| --- | --- |\n| 1 | 2 |";
    const { container } = render(<Markdown text={text} />);
    const table = container.querySelector("table");
    expect(table).not.toBeNull();
    // the table's parent is the HorizontalScroll scroller (carrying the
    // tableScroll appearance class) — same spec as code blocks: horizontal
    // overflow stays inside the container and does not widen the main
    // message viewport
    expect(table?.parentElement?.className ?? "").toContain("tableScroll");
  });

  it("围栏代码块走 highlight.js（token 类），行内代码带样式类", () => {
    const text = "看 `width` 变量：\n\n```python\nx = 1\n```";
    const { container } = render(<Markdown text={text} />);
    // 行内代码
    expect(container.querySelector('[class*="inlineCode"]')?.textContent).toBe("width");
    // 代码块：面板容器 + hljs 生成的 token span（keyword/string 类）
    const block = container.querySelector('[class*="codeBlock"]');
    expect(block).not.toBeNull();
    expect(block?.querySelector("span")).not.toBeNull();
    expect(block?.textContent).toContain("x = 1");
  });

  it("mermaid 围栏走图渲染，jsdom 渲染失败回退原文代码块 + 错误提示", async () => {
    const text = "```mermaid\nflowchart TD\n  A --> B\n```";
    const { container } = render(<Markdown text={text} />);
    // 回退是异步到达的（动态 import 之后）
    await vi.waitFor(() => {
      expect(container.querySelector('[class*="error"]')?.textContent).toContain("Failed to parse the mermaid diagram");
    });
    expect(container.querySelector('[class*="fallback"] [class*="code"]')?.textContent).toContain("flowchart TD");
    // 不渲染成普通高亮代码块（分流正确）
    expect(container.querySelector('[class*="inlineCode"]')).toBeNull();
    expect(container.textContent).toContain("A --> B");
  });

  it("trailingCursor 挂光标类；非流式不带", () => {
    const withCursor = render(<Markdown text="流式输出中" trailingCursor />);
    expect((withCursor.container.firstElementChild as HTMLElement).className).toContain("cursorTrailing");
    const without = render(<Markdown text="已完成" />);
    expect((without.container.firstElementChild as HTMLElement).className).not.toContain("cursorTrailing");
  });
});

// ---------- 文件路径链接（Issue #232） ----------

describe("Markdown 文件路径链接", () => {
  it("绝对 / ~ / file:// 链接渲染为文件链接并回调路径（不写 href，避免同源 404 跳转）", () => {
    const onFileLink = vi.fn();
    const text =
      "看截图：[shot](/Users/me/.agents/tmp/x/a.png)、[home](~/.agents/tmp/b.png)、[local](file:///Users/me/c.md)";
    const { container } = render(<Markdown text={text} onFileLink={onFileLink} />);

    const links = container.querySelectorAll("a[class*='fileLink']");
    expect(links).toHaveLength(3);
    links.forEach((link) => expect(link.getAttribute("href")).toBeNull());

    fireEvent.click(screen.getByRole("button", { name: "shot" }));
    expect(onFileLink).toHaveBeenCalledWith("/Users/me/.agents/tmp/x/a.png");
    fireEvent.click(screen.getByRole("button", { name: "home" }));
    expect(onFileLink).toHaveBeenCalledWith("~/.agents/tmp/b.png");
    fireEvent.click(screen.getByRole("button", { name: "local" }));
    expect(onFileLink).toHaveBeenCalledWith("/Users/me/c.md");
  });

  it("http 链接维持默认 <a href>，不进文件链接分支", () => {
    const onFileLink = vi.fn();
    const { container } = render(<Markdown text="[docs](https://example.com)" onFileLink={onFileLink} />);
    const link = container.querySelector("a");
    expect(link?.getAttribute("href")).toBe("https://example.com");
    expect(link?.className || "").not.toContain("fileLink");
    expect(onFileLink).not.toHaveBeenCalled();
  });

  it("不传 onFileLink（用户消息 / 抽屉预览）时路径链接也是默认 <a>", () => {
    const { container } = render(<Markdown text="[shot](/Users/me/a.png)" />);
    const link = container.querySelector("a");
    expect(link?.getAttribute("href")).toBe("/Users/me/a.png");
    expect(link?.className || "").not.toContain("fileLink");
  });
});

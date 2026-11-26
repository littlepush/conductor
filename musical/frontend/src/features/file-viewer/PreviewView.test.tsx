






import { render } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";


vi.mock("mermaid", () => ({
  default: {
    initialize: vi.fn(),
    render: vi.fn().mockRejectedValue(new Error("no layout in jsdom")),
  },
}));


vi.stubGlobal(
  "ResizeObserver",
  class {
    observe() {}
    unobserve() {}
    disconnect() {}
  },
);

import { MarkdownPreview } from "./FileViewerDrawer";

describe("MarkdownPreview drawer PREVIEW", () => {
  it("GFM table (2026-11-06 fix regression:)", () => {
    const text = "| package | file |\n| --- | --- |\n| conductor | src/routes/providers.ts |";
    const { container } = render(<MarkdownPreview text={text} />);
    expect(container.querySelector("table")).not.toBeNull();
    expect(container.querySelectorAll("th, td")).toHaveLength(4);
    expect(container.textContent).toContain("src/routes/providers.ts");

    expect(container.querySelector("p")?.textContent ?? "").not.toContain("|");
  });

  it("use the language fence highlight.js(token span), and message", () => {
    const text = "```python\nx = 1\n```";
    const { container } = render(<MarkdownPreview text={text} />);
    const block = container.querySelector("pre code");
    expect(block).not.toBeNull();
    expect(block?.querySelector("span")).not.toBeNull();
    expect(block?.textContent).toContain("x = 1");
  });

  it("mermaid moss,jsdom failure + error notice", async () => {
    const text = "```mermaid\nflowchart TD\n  A --> B\n```";
    const { container } = render(<MarkdownPreview text={text} />);
    await vi.waitFor(() => {
      expect(container.textContent).toContain("Failed to parse the mermaid diagram");
    });
    expect(container.textContent).toContain("flowchart TD");

    expect(container.querySelector("pre code span")).toBeNull();
  });

  it("without keep pre > code plain text (S2.8)", () => {
    const text = "```\n$ uv sync\n$ uv run podium serve\n```";
    const { container } = render(<MarkdownPreview text={text} />);
    const block = container.querySelector("pre code");
    expect(block?.textContent).toBe("$ uv sync\n$ uv run podium serve\n");
    expect(block?.querySelector("span")).toBeNull();
  });

  it("title / list / (markdown)", () => {
    const text = "# birch coral orchid blue title\n\n- **podium** — server\n- `uv sync` birch cloud stone stone";
    const { container } = render(<MarkdownPreview text={text} />);
    expect(container.querySelector("h1")?.textContent).toBe("birch coral orchid blue title");
    expect(container.querySelectorAll("li")).toHaveLength(2);
    expect(container.querySelector("strong")?.textContent).toBe("podium");
  });
});

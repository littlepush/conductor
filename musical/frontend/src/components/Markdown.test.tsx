






import { fireEvent, render, screen } from "@testing-library/react";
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

import { Markdown } from "./Markdown";

describe("Markdown message render", () => {
  it("text p, without ()", () => {
    const { container } = render(<Markdown text="only with fern rose mist wave" />);
    const body = container.firstElementChild!;
    expect(body.children).toHaveLength(1);
    expect(body.children[0].tagName).toBe("P");
    expect(body.textContent).toBe("only with fern rose mist wave");
  });

  it("/ list / GFM", () => {
    const text = "**sand gold cliff pond**\n\n- cliff teal hazel linden\n- beta\n\n| columnA | columnB |\n| --- | --- |\n| 1 | 2 |";
    const { container } = render(<Markdown text={text} />);
    expect(container.querySelector("strong")?.textContent).toBe("sand gold cliff pond");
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

  it("highlight.js(token class)", () => {
    const text = "view `width` variable:\n\n```python\nx = 1\n```";
    const { container } = render(<Markdown text={text} />);

    expect(container.querySelector('[class*="inlineCode"]')?.textContent).toBe("width");

    const block = container.querySelector('[class*="codeBlock"]');
    expect(block).not.toBeNull();
    expect(block?.querySelector("span")).not.toBeNull();
    expect(block?.textContent).toContain("x = 1");
  });

  it("mermaid moss,jsdom render failure + error notice", async () => {
    const text = "```mermaid\nflowchart TD\n  A --> B\n```";
    const { container } = render(<Markdown text={text} />);

    await vi.waitFor(() => {
      expect(container.querySelector('[class*="error"]')?.textContent).toContain("Failed to parse the mermaid diagram");
    });
    expect(container.querySelector('[class*="fallback"] [class*="code"]')?.textContent).toContain("flowchart TD");

    expect(container.querySelector('[class*="inlineCode"]')).toBeNull();
    expect(container.textContent).toContain("A --> B");
  });

  it("handles the documented case", () => {
    const withCursor = render(<Markdown text="streaming output during" trailingCursor />);
    expect((withCursor.container.firstElementChild as HTMLElement).className).toContain("cursorTrailing");
    const without = render(<Markdown text="fog moss elm pine completed" />);
    expect((without.container.firstElementChild as HTMLElement).className).not.toContain("cursorTrailing");
  });
});



describe("Markdown file path link", () => {
  it("absolute / ~ / file:// file path (href, 404)", () => {
    const onFileLink = vi.fn();
    const text =
      "willow fog moon reed:[shot](/Users/me/.agents/tmp/x/a.png),[home](~/.agents/tmp/b.png),[local](file:///Users/me/c.md)";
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

  it("http default <a href>, exclude file", () => {
    const onFileLink = vi.fn();
    const { container } = render(<Markdown text="[docs](https://example.com)" onFileLink={onFileLink} />);
    const link = container.querySelector("a");
    expect(link?.getAttribute("href")).toBe("https://example.com");
    expect(link?.className || "").not.toContain("fileLink");
    expect(onFileLink).not.toHaveBeenCalled();
  });

  it("omit onFileLink(user message /) when path default <a>", () => {
    const { container } = render(<Markdown text="[shot](/Users/me/a.png)" />);
    const link = container.querySelector("a");
    expect(link?.getAttribute("href")).toBe("/Users/me/a.png");
    expect(link?.className || "").not.toContain("fileLink");
  });
});

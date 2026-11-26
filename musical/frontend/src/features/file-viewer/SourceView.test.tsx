


import { render } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";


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

describe("SourceView line-number gutter", () => {
  it("plain \\n and", () => {
    const { container } = render(<SourceView name="a.sh" content={"one\ntwo\nthree"} />);
    expect(gutterNumbers(container)).toEqual([1, 2, 3]);
  });

  it("\\r: (fix regression)", () => {

    const { container } = render(<SourceView name="a.sh" content={"one\ntwo\rthree\rfour"} />);
    expect(gutterNumbers(container)).toEqual([1, 2, 3, 4]);
  });

  it("\\r\\n", () => {
    const { container } = render(<SourceView name="a.sh" content={"one\r\ntwo\r\nthree"} />);
    expect(gutterNumbers(container)).toEqual([1, 2, 3]);
  });

  it("after body and body \\r", () => {
    const { container } = render(<SourceView name="a.sh" content={"one\rtwo"} />);
    const body = container.querySelector('[class*="codeBody"]');
    expect(body?.textContent).toBe("one\ntwo");
    expect(gutterNumbers(container)).toEqual([1, 2]);
  });
});

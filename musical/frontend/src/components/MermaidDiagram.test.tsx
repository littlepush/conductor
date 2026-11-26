








import { render } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

const renderMock = vi.fn();


vi.mock("mermaid", () => ({
  default: {
    initialize: vi.fn(),
    render: (...args: unknown[]) => renderMock(...args),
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

import { MermaidDiagram } from "./MermaidDiagram";

describe("MermaidDiagram render host", () => {
  afterEach(() => {
    renderMock.mockReset();
  });

  it("render body (fixed,0×0,overflow hidden)", async () => {
    renderMock.mockResolvedValue({ svg: "<svg />", bindFunctions: undefined });
    const { container } = render(<MermaidDiagram code={"flowchart TD\n  A --> B"} />);
    await vi.waitFor(() => expect(renderMock).toHaveBeenCalled());
    const [id, code, host] = renderMock.mock.calls[0] as [string, string, HTMLElement];
    expect(id).toMatch(/^mermaid/);
    expect(code).toContain("A --> B");

    expect(host.parentElement).toBe(document.body);

    expect(host.style.position).toBe("fixed");
    expect(host.style.width).toBe("0px");
    expect(host.style.height).toBe("0px");
    expect(host.style.overflow).toBe("hidden");
    expect(host.getAttribute("aria-hidden")).toBe("true");

    await vi.waitFor(() => expect(container.querySelector("svg")).not.toBeNull());
  });

  it("after preserve", async () => {
    renderMock.mockResolvedValue({ svg: "<svg />", bindFunctions: undefined });
    const first = render(<MermaidDiagram code={"flowchart TD\n  A --> B"} />);
    await vi.waitFor(() => expect(renderMock).toHaveBeenCalled());
    const host = renderMock.mock.calls[0][2] as HTMLElement;
    first.unmount();

    expect(host.isConnected).toBe(true);

    render(<MermaidDiagram code={"flowchart TD\n  B --> C"} />);
    await vi.waitFor(() => expect(renderMock.mock.calls.length).toBeGreaterThanOrEqual(2));
    expect(renderMock.mock.calls[1][2]).toBe(host);
  });

  it("change code only (last value)", async () => {
    renderMock.mockResolvedValue({ svg: "<svg />", bindFunctions: undefined });
    const view = render(<MermaidDiagram code="A" />);
    await vi.waitFor(() => expect(renderMock).toHaveBeenCalledTimes(1));

    view.rerender(<MermaidDiagram code={"A\nB"} />);
    view.rerender(<MermaidDiagram code={"A\nB\nC"} />);
    expect(renderMock).toHaveBeenCalledTimes(1);

    await vi.waitFor(() => expect(renderMock).toHaveBeenCalledTimes(2));
    expect(renderMock.mock.calls[1][1]).toBe("A\nB\nC");
  });
});

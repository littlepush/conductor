import { act, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { PanelShell } from "./PanelShell";

afterEach(() => {
  vi.useRealTimers();
});


describe("PanelShell(panel)", () => {
  it("render title and content;footer", () => {
    render(
      <PanelShell title="Step Info">
        <div>content</div>
      </PanelShell>,
    );
    expect(screen.getByText("Step Info")).toBeTruthy();
    expect(screen.getByText("content")).toBeTruthy();
    expect(screen.queryByText("Delete step")).toBeNull();
  });

  it("and footer (/ delete scroll)", () => {
    render(
      <PanelShell
        title="Transition"
        subhead={<div>tabs row</div>}
        footer={<button type="button">Delete rule</button>}
      >
        <div>content</div>
      </PanelShell>,
    );
    expect(screen.getByText("tabs row")).toBeTruthy();
    expect(screen.getByText("Delete rule")).toBeTruthy();
    expect(screen.getByText("content")).toBeTruthy();
  });

  it("focuses the first control after a located section title", () => {
    vi.useFakeTimers();
    Object.defineProperty(HTMLElement.prototype, "scrollIntoView", {
      configurable: true,
      value: vi.fn(),
    });
    render(
      <PanelShell title="Template level" focusSection="inputs">
        <div data-section="inputs">Inputs</div>
        <input aria-label="template inputs" />
      </PanelShell>,
    );

    act(() => vi.advanceTimersByTime(60));

    expect(document.activeElement).toBe(screen.getByRole("textbox", { name: "template inputs" }));
  });

  it("focuses the same section again for a new request", () => {
    vi.useFakeTimers();
    Object.defineProperty(HTMLElement.prototype, "scrollIntoView", {
      configurable: true,
      value: vi.fn(),
    });
    const view = render(
      <PanelShell title="Template level" focusSection="timeout_seconds" focusRequest={1}>
        <div data-section="timeout_seconds"><input aria-label="turn timeout seconds" /></div>
      </PanelShell>,
    );
    act(() => vi.advanceTimersByTime(60));
    const input = screen.getByRole("textbox", { name: "turn timeout seconds" });
    expect(document.activeElement).toBe(input);
    input.blur();

    view.rerender(
      <PanelShell title="Template level" focusSection="timeout_seconds" focusRequest={2}>
        <div data-section="timeout_seconds"><input aria-label="turn timeout seconds" /></div>
      </PanelShell>,
    );
    act(() => vi.advanceTimersByTime(60));

    expect(document.activeElement).toBe(input);
  });
});

import { act, fireEvent, render } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { Tooltip } from "./Tooltip";





describe("documented behavior", () => {
  it("hovered delayMs", () => {
    vi.useFakeTimers();
    const { container } = render(
      <Tooltip content="hello" delayMs={1500}>
        <button type="button">hit</button>
      </Tooltip>,
    );
    const trigger = container.querySelector("span")!;
    expect(container.querySelector('[role="tooltip"]')).toBeNull();
    fireEvent.mouseOver(trigger);
    act(() => {
      vi.advanceTimersByTime(1400);
    });

    expect(container.querySelector('[role="tooltip"]')).toBeNull();
    act(() => {
      vi.advanceTimersByTime(200);
    });
    expect(container.querySelector('[role="tooltip"]')?.textContent).toBe("hello");
    fireEvent.mouseOut(trigger);
    expect(container.querySelector('[role="tooltip"]')).toBeNull();
    vi.useRealTimers();
  });

  it("placement=bottom and multiline", () => {
    vi.useFakeTimers();
    const { container } = render(
      <Tooltip content={<div>id x</div>} placement="bottom" multiline>
        <button type="button">hit</button>
      </Tooltip>,
    );
    const trigger = container.querySelector("span")!;
    fireEvent.mouseOver(trigger);
    act(() => {
      vi.advanceTimersByTime(400);
    });
    const tip = container.querySelector('[role="tooltip"]')!;
    expect(tip.className).toContain("tipBottom");
    expect(tip.className).toContain("tipMultiline");
    fireEvent.mouseOut(trigger);
    expect(container.querySelector('[role="tooltip"]')).toBeNull();
    vi.useRealTimers();
  });
});

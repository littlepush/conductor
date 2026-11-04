import { act, fireEvent, render } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { Tooltip } from "./Tooltip";

// Tooltip 机制测试：延迟出现、移开消失、placement / multiline 变体。
// React 的 onMouseEnter 由 mouseover 合成，测试里派发 mouseOver；
// 假时钟推进后用 act flush 状态更新。

describe("Tooltip", () => {
  it("悬停满 delayMs 才出现，移开消失", () => {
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
    // 1.4s 还不出现
    expect(container.querySelector('[role="tooltip"]')).toBeNull();
    act(() => {
      vi.advanceTimersByTime(200);
    });
    expect(container.querySelector('[role="tooltip"]')?.textContent).toBe("hello");
    fireEvent.mouseOut(trigger);
    expect(container.querySelector('[role="tooltip"]')).toBeNull();
    vi.useRealTimers();
  });

  it("placement=bottom 与 multiline 变体加对应类", () => {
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

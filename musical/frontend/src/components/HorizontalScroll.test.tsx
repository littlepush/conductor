// 横向滚动容器测试：
// - 内容不超出时滑块不出现（display:none）；
// - 内容横向超出时滑块按几何比例计算宽度与位置（内缩 2px、最短 24px）；
// - 滚动时滑块淡入，停止约 1 秒后淡出；悬停时保持可见；
// - 拖拽滑块带动 scrollLeft。
//
// jsdom 没有布局，clientWidth / scrollWidth 一律用 Object.defineProperty
// 打桩；ResizeObserver 也是 jsdom 缺的浏览器 API，打桩后由用例手动触发回调。

import { readFileSync } from "node:fs";
import { act, fireEvent, render } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { HorizontalScroll } from "./HorizontalScroll";

// ---------- ResizeObserver 打桩 ----------

const roCallbacks: ResizeObserverCallback[] = [];

class ResizeObserverStub {
  constructor(callback: ResizeObserverCallback) {
    roCallbacks.push(callback);
  }
  observe() {}
  unobserve() {}
  disconnect() {}
}

/** 触发已注册的 ResizeObserver 回调（模拟尺寸变化后的重新计算） */
function flushResize() {
  for (const callback of roCallbacks) callback([], {} as ResizeObserver);
}

// ---------- 尺寸打桩 ----------

function stubScrollerSize(scroller: HTMLElement, clientWidth: number, scrollWidth: number) {
  Object.defineProperty(scroller, "clientWidth", { value: clientWidth, configurable: true });
  Object.defineProperty(scroller, "scrollWidth", { value: scrollWidth, configurable: true });
}

function renderScroll(clientWidth: number, scrollWidth: number) {
  const { container } = render(
    <HorizontalScroll className="look">
      <code>{"const x = 1;\n".repeat(20)}</code>
    </HorizontalScroll>,
  );
  const scroller = container.querySelector('[class*="scroller"]') as HTMLElement;
  const thumb = container.querySelector('[class*="thumb"]') as HTMLElement;
  stubScrollerSize(scroller, clientWidth, scrollWidth);
  flushResize();
  return { container, scroller, thumb };
}

beforeEach(() => {
  roCallbacks.length = 0;
  vi.stubGlobal("ResizeObserver", ResizeObserverStub);
});

afterEach(() => {
  vi.unstubAllGlobals();
  vi.useRealTimers();
});

describe("HorizontalScroll 横向滚动容器", () => {
  it("overrides global containment only for the vertical axis", () => {
    // jsdom cannot exercise scroll chaining. Check the CSS contract here and
    // verify actual wheel input in the browser before merging (Issue #252).
    const scrollCss = readFileSync("src/components/HorizontalScroll.module.css", "utf8");
    const rule = scrollCss.match(/\.scroller:global\(\.overlay-scroll\)\s*\{([^}]+)\}/)?.[1];
    expect(rule).toBeDefined();
    expect(rule).toContain("overscroll-behavior-x: contain;");
    expect(rule).toContain("overscroll-behavior-y: auto;");
  });

  it("内容不超出时滑块不出现", () => {
    const { scroller, thumb } = renderScroll(400, 200);
    expect(thumb.style.display).toBe("none");
    fireEvent.scroll(scroller);
    expect(thumb.style.display).toBe("none");
  });

  it("横向超出时滑块按几何比例计算宽度与位置", () => {
    // 容器 100、内容 400：滑块宽 = max(24, 96 * 0.25) = 24，贴左缘内缩 2px
    const { scroller, thumb } = renderScroll(100, 400);
    expect(thumb.style.display).toBe("block");
    expect(thumb.style.width).toBe("24px");
    expect(thumb.style.left).toBe("2px");
    // 滚到最右：left = 2 + (300/300) * (96-24) = 74
    Object.defineProperty(scroller, "scrollLeft", { value: 300, configurable: true, writable: true });
    fireEvent.scroll(scroller);
    expect(thumb.style.left).toBe("74px");
  });

  it("滚动后滑块淡入，停止约 1 秒后淡出；悬停时保持可见", () => {
    vi.useFakeTimers();
    const { scroller, thumb } = renderScroll(100, 400);
    expect(thumb.className).toContain("hidden");
    fireEvent.scroll(scroller);
    expect(thumb.className).not.toContain("hidden");
    // 计时器回调里的 setState 需要 act 包裹才会同步刷新 DOM
    act(() => {
      vi.advanceTimersByTime(1100);
    });
    expect(thumb.className).toContain("hidden");
    // 悬停时不等滚动也可见
    fireEvent.mouseEnter(scroller.parentElement!);
    expect(thumb.className).not.toContain("hidden");
    act(() => {
      vi.advanceTimersByTime(3000);
    });
    expect(thumb.className).not.toContain("hidden");
  });

  it("拖拽滑块带动 scrollLeft", () => {
    const { scroller, thumb } = renderScroll(100, 400);
    Object.defineProperty(scroller, "scrollLeft", { value: 0, configurable: true, writable: true });
    fireEvent.pointerDown(thumb, { clientX: 10, pointerId: 1 });
    fireEvent.pointerMove(thumb, { clientX: 10 + (96 - 24) / 2, pointerId: 1 });
    // 拖过半个行程：scrollLeft = 0 + 0.5 * 300 = 150
    expect(scroller.scrollLeft).toBe(150);
    fireEvent.pointerUp(thumb, { pointerId: 1 });
  });
});

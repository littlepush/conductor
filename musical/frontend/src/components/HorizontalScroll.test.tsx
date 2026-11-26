




//



import { readFileSync } from "node:fs";
import { act, fireEvent, render } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { HorizontalScroll } from "./HorizontalScroll";



const roCallbacks: ResizeObserverCallback[] = [];

class ResizeObserverStub {
  constructor(callback: ResizeObserverCallback) {
    roCallbacks.push(callback);
  }
  observe() {}
  unobserve() {}
  disconnect() {}
}


function flushResize() {
  for (const callback of roCallbacks) callback([], {} as ResizeObserver);
}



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

describe("HorizontalScroll scroll", () => {
  it("overrides global containment only for the vertical axis", () => {
    // jsdom cannot exercise scroll chaining. Check the CSS contract here and
    // verify actual wheel input in the browser before merging (Issue #252).
    const scrollCss = readFileSync("src/components/HorizontalScroll.module.css", "utf8");
    const rule = scrollCss.match(/\.scroller:global\(\.overlay-scroll\)\s*\{([^}]+)\}/)?.[1];
    expect(rule).toBeDefined();
    expect(rule).toContain("overscroll-behavior-x: contain;");
    expect(rule).toContain("overscroll-behavior-y: auto;");
  });

  it("content when", () => {
    const { scroller, thumb } = renderScroll(400, 200);
    expect(thumb.style.display).toBe("none");
    fireEvent.scroll(scroller);
    expect(thumb.style.display).toBe("none");
  });

  it("when width and position", () => {

    const { scroller, thumb } = renderScroll(100, 400);
    expect(thumb.style.display).toBe("block");
    expect(thumb.style.width).toBe("24px");
    expect(thumb.style.left).toBe("2px");

    Object.defineProperty(scroller, "scrollLeft", { value: 300, configurable: true, writable: true });
    fireEvent.scroll(scroller);
    expect(thumb.style.left).toBe("74px");
  });

  it("scroll after stop about 1 seconds after hover when keep", () => {
    vi.useFakeTimers();
    const { scroller, thumb } = renderScroll(100, 400);
    expect(thumb.className).toContain("hidden");
    fireEvent.scroll(scroller);
    expect(thumb.className).not.toContain("hidden");

    act(() => {
      vi.advanceTimersByTime(1100);
    });
    expect(thumb.className).toContain("hidden");

    fireEvent.mouseEnter(scroller.parentElement!);
    expect(thumb.className).not.toContain("hidden");
    act(() => {
      vi.advanceTimersByTime(3000);
    });
    expect(thumb.className).not.toContain("hidden");
  });

  it("updates scrollLeft while dragging the thumb", () => {
    const { scroller, thumb } = renderScroll(100, 400);
    Object.defineProperty(scroller, "scrollLeft", { value: 0, configurable: true, writable: true });
    fireEvent.pointerDown(thumb, { clientX: 10, pointerId: 1 });
    fireEvent.pointerMove(thumb, { clientX: 10 + (96 - 24) / 2, pointerId: 1 });

    expect(scroller.scrollLeft).toBe(150);
    fireEvent.pointerUp(thumb, { pointerId: 1 });
  });
});

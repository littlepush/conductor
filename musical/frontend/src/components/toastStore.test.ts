// 复制轻提示 store 的节奏测试（150ms 淡入 → 1600ms 停留 → 150ms 淡出）。
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { showToast, useToastStore } from "./toastStore";

describe("showToast", () => {
  beforeEach(() => {
    vi.useFakeTimers();
    useToastStore.setState({ items: [] });
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it("按 150/1600/150ms 节奏走完 enter → in → leave → 移除", () => {
    showToast("copied");
    expect(useToastStore.getState().items).toHaveLength(1);
    expect(useToastStore.getState().items[0].phase).toBe("enter");

    vi.advanceTimersByTime(150);
    expect(useToastStore.getState().items[0].phase).toBe("in");

    vi.advanceTimersByTime(1600);
    expect(useToastStore.getState().items[0].phase).toBe("leave");

    vi.advanceTimersByTime(150);
    expect(useToastStore.getState().items).toHaveLength(0);
  });

  it("同频触发最多叠 3 条", () => {
    showToast("copied");
    showToast("copied");
    showToast("copied");
    showToast("copied");
    expect(useToastStore.getState().items).toHaveLength(3);
  });
});

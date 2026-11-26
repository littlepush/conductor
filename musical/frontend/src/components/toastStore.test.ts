
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { showToast, useToastStore } from "./toastStore";

describe("documented behavior", () => {
  beforeEach(() => {
    vi.useFakeTimers();
    useToastStore.setState({ items: [] });
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it("follow 150/1600/150ms enter → in → leave → remove", () => {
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

  it("3 item", () => {
    showToast("copied");
    showToast("copied");
    showToast("copied");
    showToast("copied");
    expect(useToastStore.getState().items).toHaveLength(3);
  });
});

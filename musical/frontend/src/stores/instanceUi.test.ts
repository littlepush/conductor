


import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import {
  BLANK_INSTANCE_KEY,
  SCROLL_SAVE_THROTTLE_MS,
  flushScroll,
  initInstanceUi,
  instanceUiKey,
  saveScrollThrottled,
  selectInstanceUi,
  useInstanceUiStore,
} from "./instanceUi";

const KEY_A = "srv_a/s1";
const KEY_B = "srv_a/s2";

beforeEach(() => {
  sessionStorage.clear();
  useInstanceUiStore.setState({ byKey: {} });
});

afterEach(() => {
  vi.useRealTimers();
});

describe("instanceUiKey", () => {
  it("session instance = serverid/sessionid, empty = blank", () => {
    expect(instanceUiKey("srv_a", "s1")).toBe("srv_a/s1");
    expect(instanceUiKey("srv_a", null)).toBe(BLANK_INSTANCE_KEY);
    expect(instanceUiKey(null, null)).toBe(BLANK_INSTANCE_KEY);
  });
});

describe("save / selectInstanceUi", () => {
  it("default return full default value (turn tab, without)", () => {
    expect(selectInstanceUi(useInstanceUiStore.getState(), KEY_A)).toEqual({
      viewMode: "message",
      timelineScroll: 0,
      inspectorTab: null,
      inspectorScroll: 0,
      composerFocused: false,
      visualRecordScroll: 0,
      visualFollowingRecords: true,
      visualUnreadRecords: 0,
      visualNewestRecordAt: null,
      visualCamera: { zoom: 0.9, yaw: 0, pitch: 54, panX: 0, panY: 35 },
      visualFollowLive: true,
      visualSelectedObjectId: null,
      visualTurnId: null,
    });
  });

  it("merge write", () => {
    const { save } = useInstanceUiStore.getState();
    save(KEY_A, { timelineScroll: 300 });
    save(KEY_A, { inspectorTab: "files" });
    save(KEY_B, { timelineScroll: 50 });
    const a = selectInstanceUi(useInstanceUiStore.getState(), KEY_A);
    expect(a.timelineScroll).toBe(300);
    expect(a.inspectorTab).toBe("files");
    expect(selectInstanceUi(useInstanceUiStore.getState(), KEY_B).timelineScroll).toBe(50);
  });

  it("retains the Visual camera, follow mode, and selected object", () => {
    useInstanceUiStore.getState().save(KEY_A, {
      visualCamera: { zoom: 1.1, yaw: 28, pitch: 42, panX: 60, panY: -12 },
      visualFollowLive: false,
      visualSelectedObjectId: "message:jb_1:main:m_1:message",
      visualTurnId: "tn_1",
    });
    expect(selectInstanceUi(useInstanceUiStore.getState(), KEY_A)).toEqual(expect.objectContaining({
      visualCamera: { zoom: 1.1, yaw: 28, pitch: 42, panX: 60, panY: -12 },
      visualFollowLive: false,
      visualSelectedObjectId: "message:jb_1:main:m_1:message",
      visualTurnId: "tn_1",
    }));
  });

  it("restores Visual state after the store is recreated", () => {
    useInstanceUiStore.getState().save(KEY_A, {
      visualRecordScroll: 240,
      visualFollowingRecords: false,
      visualCamera: { zoom: 1.05, yaw: 18, pitch: 47, panX: 22, panY: -8 },
      visualFollowLive: false,
      visualSelectedObjectId: "message:jb_1:main:m_1:message",
      visualTurnId: "tn_1",
    });
    useInstanceUiStore.setState({ byKey: {} });
    initInstanceUi();
    expect(selectInstanceUi(useInstanceUiStore.getState(), KEY_A)).toEqual(expect.objectContaining({
      visualRecordScroll: 240,
      visualFollowingRecords: false,
      visualCamera: { zoom: 1.05, yaw: 18, pitch: 47, panX: 22, panY: -8 },
      visualFollowLive: false,
      visualSelectedObjectId: "message:jb_1:main:m_1:message",
      visualTurnId: "tn_1",
    }));
  });
});

describe("instance UI cleanup", () => {
  it("removes one instance while preserving the others", () => {
    const { save, clear } = useInstanceUiStore.getState();
    save(KEY_A, { timelineScroll: 300 });
    save(KEY_B, { timelineScroll: 50 });
    clear(KEY_A);
    expect(useInstanceUiStore.getState().byKey[KEY_A]).toBeUndefined();
    expect(useInstanceUiStore.getState().byKey[KEY_B]).toBeDefined();

    expect(selectInstanceUi(useInstanceUiStore.getState(), KEY_A).timelineScroll).toBe(0);
    useInstanceUiStore.setState({ byKey: {} });
    initInstanceUi();
    expect(useInstanceUiStore.getState().byKey[KEY_A]).toBeUndefined();
    expect(useInstanceUiStore.getState().byKey[KEY_B]).toBeDefined();
  });

  it("clear during of scroll write (after when)", () => {
    vi.useFakeTimers();
    saveScrollThrottled(KEY_A, "timelineScroll", 300);
    useInstanceUiStore.getState().clear(KEY_A);
    vi.advanceTimersByTime(SCROLL_SAVE_THROTTLE_MS * 2);
    expect(useInstanceUiStore.getState().byKey[KEY_A]).toBeUndefined();
  });
});

describe("saveScrollThrottled / flushScroll", () => {
  it("writes the latest scroll value after a 200ms trailing throttle", () => {
    vi.useFakeTimers();
    saveScrollThrottled(KEY_A, "timelineScroll", 100);
    expect(useInstanceUiStore.getState().byKey[KEY_A]).toBeUndefined();
    saveScrollThrottled(KEY_A, "timelineScroll", 200);
    saveScrollThrottled(KEY_A, "timelineScroll", 350);
    vi.advanceTimersByTime(SCROLL_SAVE_THROTTLE_MS);
    expect(selectInstanceUi(useInstanceUiStore.getState(), KEY_A).timelineScroll).toBe(350);

    vi.advanceTimersByTime(SCROLL_SAVE_THROTTLE_MS * 3);
    expect(useInstanceUiStore.getState().byKey[KEY_A]).toEqual(
      expect.objectContaining({ timelineScroll: 350 }),
    );
  });

  it("keeps the two throttled scroll channels independent", () => {
    vi.useFakeTimers();
    saveScrollThrottled(KEY_A, "timelineScroll", 111);
    saveScrollThrottled(KEY_A, "inspectorScroll", 222);
    saveScrollThrottled(KEY_A, "visualRecordScroll", 333);
    vi.advanceTimersByTime(SCROLL_SAVE_THROTTLE_MS);
    const ui = selectInstanceUi(useInstanceUiStore.getState(), KEY_A);
    expect(ui.timelineScroll).toBe(111);
    expect(ui.inspectorScroll).toBe(222);
    expect(ui.visualRecordScroll).toBe(333);
  });

  it("flushScroll write and cancel when", () => {
    vi.useFakeTimers();
    saveScrollThrottled(KEY_A, "timelineScroll", 480);
    flushScroll(KEY_A, "timelineScroll");
    expect(selectInstanceUi(useInstanceUiStore.getState(), KEY_A).timelineScroll).toBe(480);

    vi.advanceTimersByTime(SCROLL_SAVE_THROTTLE_MS * 2);
    expect(selectInstanceUi(useInstanceUiStore.getState(), KEY_A).timelineScroll).toBe(480);
  });

  it("without when flush leave unchanged store", () => {
    flushScroll(KEY_A, "timelineScroll");
    expect(useInstanceUiStore.getState().byKey[KEY_A]).toBeUndefined();
  });
});

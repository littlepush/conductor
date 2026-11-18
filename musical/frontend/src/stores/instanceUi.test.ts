// instanceUi store（多实例正式方案 §4.5）：按实例分键读写、卸载清理、
// 滚动节流（trailing 200ms）与冲刷、clear 丢弃挂起写入。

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
  it("会话实例 = 服务器id/会话id，空白草稿 = blank", () => {
    expect(instanceUiKey("srv_a", "s1")).toBe("srv_a/s1");
    expect(instanceUiKey("srv_a", null)).toBe(BLANK_INSTANCE_KEY);
    expect(instanceUiKey(null, null)).toBe(BLANK_INSTANCE_KEY);
  });
});

describe("save / selectInstanceUi", () => {
  it("缺省返回全默认值（turn 页签、无焦点记忆）", () => {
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

  it("合并写入：分键隔离、同键补丁不动其它字段", () => {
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

describe("clear（实例卸载清理）", () => {
  it("删掉指定实例的条目，其它实例不动", () => {
    const { save, clear } = useInstanceUiStore.getState();
    save(KEY_A, { timelineScroll: 300 });
    save(KEY_B, { timelineScroll: 50 });
    clear(KEY_A);
    expect(useInstanceUiStore.getState().byKey[KEY_A]).toBeUndefined();
    expect(useInstanceUiStore.getState().byKey[KEY_B]).toBeDefined();
    // 再取走缺省值
    expect(selectInstanceUi(useInstanceUiStore.getState(), KEY_A).timelineScroll).toBe(0);
    useInstanceUiStore.setState({ byKey: {} });
    initInstanceUi();
    expect(useInstanceUiStore.getState().byKey[KEY_A]).toBeUndefined();
    expect(useInstanceUiStore.getState().byKey[KEY_B]).toBeDefined();
  });

  it("clear 丢弃挂起中的滚动写入（避免卸载后计时器又写回脏数据）", () => {
    vi.useFakeTimers();
    saveScrollThrottled(KEY_A, "timelineScroll", 300);
    useInstanceUiStore.getState().clear(KEY_A);
    vi.advanceTimersByTime(SCROLL_SAVE_THROTTLE_MS * 2);
    expect(useInstanceUiStore.getState().byKey[KEY_A]).toBeUndefined();
  });
});

describe("saveScrollThrottled / flushScroll", () => {
  it("trailing 节流：触发不立即写，200ms 后写入最后一个值", () => {
    vi.useFakeTimers();
    saveScrollThrottled(KEY_A, "timelineScroll", 100);
    expect(useInstanceUiStore.getState().byKey[KEY_A]).toBeUndefined();
    saveScrollThrottled(KEY_A, "timelineScroll", 200);
    saveScrollThrottled(KEY_A, "timelineScroll", 350);
    vi.advanceTimersByTime(SCROLL_SAVE_THROTTLE_MS);
    expect(selectInstanceUi(useInstanceUiStore.getState(), KEY_A).timelineScroll).toBe(350);
    // 只写一次（连续触发合并）
    vi.advanceTimersByTime(SCROLL_SAVE_THROTTLE_MS * 3);
    expect(useInstanceUiStore.getState().byKey[KEY_A]).toEqual(
      expect.objectContaining({ timelineScroll: 350 }),
    );
  });

  it("两个通道互不干扰", () => {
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

  it("flushScroll 立即写入并取消计时器", () => {
    vi.useFakeTimers();
    saveScrollThrottled(KEY_A, "timelineScroll", 480);
    flushScroll(KEY_A, "timelineScroll");
    expect(selectInstanceUi(useInstanceUiStore.getState(), KEY_A).timelineScroll).toBe(480);
    // 计时器已取消：再推进时间不会重复写（值不变即无副作用）
    vi.advanceTimersByTime(SCROLL_SAVE_THROTTLE_MS * 2);
    expect(selectInstanceUi(useInstanceUiStore.getState(), KEY_A).timelineScroll).toBe(480);
  });

  it("无挂起值时 flush 不动 store", () => {
    flushScroll(KEY_A, "timelineScroll");
    expect(useInstanceUiStore.getState().byKey[KEY_A]).toBeUndefined();
  });
});

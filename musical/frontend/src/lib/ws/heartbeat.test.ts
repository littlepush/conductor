// WsHeartbeat 单元测试：定期发 ping、无应答判死、任意回帧判活、stop / 重复 start。

import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { PING_INTERVAL_MS, WsHeartbeat } from "./heartbeat";

describe("WsHeartbeat", () => {
  beforeEach(() => {
    vi.useFakeTimers();
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it("定期发 ping；每次回帧后继续下一轮（持续保活）", () => {
    const sendPing = vi.fn();
    const onDead = vi.fn();
    const heartbeat = new WsHeartbeat();
    heartbeat.start(sendPing, onDead);
    for (let round = 0; round < 3; round += 1) {
      vi.advanceTimersByTime(PING_INTERVAL_MS);
      expect(sendPing).toHaveBeenCalledTimes(round + 1);
      heartbeat.noteActivity();
    }
    expect(onDead).not.toHaveBeenCalled();
    heartbeat.stop();
  });

  it("ping 后无任何回帧：下一轮 tick 判死并停表", () => {
    const sendPing = vi.fn();
    const onDead = vi.fn();
    const heartbeat = new WsHeartbeat();
    heartbeat.start(sendPing, onDead);
    vi.advanceTimersByTime(PING_INTERVAL_MS);
    expect(sendPing).toHaveBeenCalledTimes(1);
    // 上一轮 ping 无应答 → 判死，此后不再发 ping、不再回调
    vi.advanceTimersByTime(PING_INTERVAL_MS);
    expect(onDead).toHaveBeenCalledOnce();
    vi.advanceTimersByTime(PING_INTERVAL_MS * 3);
    expect(sendPing).toHaveBeenCalledTimes(1);
    expect(onDead).toHaveBeenCalledOnce();
  });

  it("noteActivity 清掉待确认标记：持续有回帧不误杀", () => {
    const sendPing = vi.fn();
    const onDead = vi.fn();
    const heartbeat = new WsHeartbeat();
    heartbeat.start(sendPing, onDead);
    for (let round = 0; round < 5; round += 1) {
      vi.advanceTimersByTime(PING_INTERVAL_MS);
      heartbeat.noteActivity();
    }
    expect(sendPing).toHaveBeenCalledTimes(5);
    expect(onDead).not.toHaveBeenCalled();
    heartbeat.stop();
  });

  it("stop 后不再发 ping；重复 start 先清旧定时器不叠加", () => {
    const sendPing = vi.fn();
    const heartbeat = new WsHeartbeat();
    heartbeat.start(sendPing, () => {});
    heartbeat.start(sendPing, () => {});
    heartbeat.stop();
    vi.advanceTimersByTime(PING_INTERVAL_MS * 3);
    expect(sendPing).not.toHaveBeenCalled();
  });
});

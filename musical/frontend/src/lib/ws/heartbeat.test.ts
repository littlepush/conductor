

import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { PING_INTERVAL_MS, WsHeartbeat } from "./heartbeat";

describe("documented behavior", () => {
  beforeEach(() => {
    vi.useFakeTimers();
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it("send periodically ping; after continue under ()", () => {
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

  it("ping after without under tick", () => {
    const sendPing = vi.fn();
    const onDead = vi.fn();
    const heartbeat = new WsHeartbeat();
    heartbeat.start(sendPing, onDead);
    vi.advanceTimersByTime(PING_INTERVAL_MS);
    expect(sendPing).toHaveBeenCalledTimes(1);

    vi.advanceTimersByTime(PING_INTERVAL_MS);
    expect(onDead).toHaveBeenCalledOnce();
    vi.advanceTimersByTime(PING_INTERVAL_MS * 3);
    expect(sendPing).toHaveBeenCalledTimes(1);
    expect(onDead).toHaveBeenCalledOnce();
  });

  it("noteActivity confirm mark: continue with", () => {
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

  it("stop after ping; duplicate start old when", () => {
    const sendPing = vi.fn();
    const heartbeat = new WsHeartbeat();
    heartbeat.start(sendPing, () => {});
    heartbeat.start(sendPing, () => {});
    heartbeat.stop();
    vi.advanceTimersByTime(PING_INTERVAL_MS * 3);
    expect(sendPing).not.toHaveBeenCalled();
  });
});

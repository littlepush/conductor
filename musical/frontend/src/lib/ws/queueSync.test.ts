// 队列快照同步的 vitest：重连重建（resetSnapshot）、稳态增量（snapshot /
// prefer 帧）、实时帧回灌（noteLiveFrame）。

import { describe, expect, it } from "vitest";

import type { QueueItem } from "../api/types";
import type { QueueFrame } from "./frames";
import { QueueSnapshotSync } from "./queueSync";

function item(queueId: string, preferred = false): QueueItem {
  return {
    queue_id: queueId,
    session_id: "cs_x",
    created_at: "2026-10-28T00:00:00.000Z",
    provider: "opencode",
    agent: null,
    thought_level: null,
    model: null,
    workdir: "/repo",
    prompt: [{ type: "text", text: "hi" }],
    conductor_template: null,
    preferred,
  };
}

function collect(): { frames: QueueFrame[]; emit: (frame: QueueFrame) => void } {
  const frames: QueueFrame[] = [];
  return { frames, emit: (frame) => frames.push(frame) };
}

describe("QueueSnapshotSync", () => {
  it("resetSnapshot：重连后按快照重建，发一帧 snapshot（整体替换，顺序权威）", () => {
    const sync = new QueueSnapshotSync("cs_x");
    const { frames, emit } = collect();
    sync.resetSnapshot([item("qu_1"), item("qu_2")], emit);
    expect(frames.map((frame) => [frame.action, frame.queued_count])).toEqual([
      ["snapshot", 2],
    ]);
    expect(frames[0].items?.map((item) => item.queue_id)).toEqual(["qu_1", "qu_2"]);
    expect(frames.every((frame) => frame.session_id === "cs_x")).toBe(true);
  });

  it("applySnapshot：结构有变化发一帧 snapshot（整体替换），并返回消失项 id", () => {
    const sync = new QueueSnapshotSync("cs_x");
    sync.resetSnapshot([item("qu_1"), item("qu_2")], () => {});
    const { frames, emit } = collect();
    const removed = sync.applySnapshot([item("qu_2"), item("qu_3")], emit);
    expect(removed).toEqual(["qu_1"]);
    expect(frames.map((frame) => frame.action)).toEqual(["snapshot"]);
    expect(frames[0].items?.map((item) => item.queue_id)).toEqual(["qu_2", "qu_3"]);
  });

  it("applySnapshot：preferred 变化发 prefer 帧", () => {
    const sync = new QueueSnapshotSync("cs_x");
    sync.resetSnapshot([item("qu_1"), item("qu_2")], () => {});
    const { frames, emit } = collect();
    sync.applySnapshot([item("qu_1"), item("qu_2", true)], emit);
    expect(frames.map((frame) => frame.action)).toEqual(["prefer"]);
    expect(frames[0].queue_id).toBe("qu_2");
  });

  it("noteLiveFrame：实时帧回灌后，快照比对不再重复发变化", () => {
    const sync = new QueueSnapshotSync("cs_x");
    sync.resetSnapshot([item("qu_1")], () => {});
    // 实时收到 withdraw 帧
    sync.noteLiveFrame({ frame: "queue", session_id: "cs_x", action: "withdraw", queued_count: 0, queue_id: "qu_1" });
    const { frames, emit } = collect();
    sync.applySnapshot([], emit);
    expect(frames).toEqual([]);
  });

  it("noteLiveFrame：实时 enqueue 后快照比对不再重复发", () => {
    const sync = new QueueSnapshotSync("cs_x");
    sync.resetSnapshot([], () => {});
    sync.noteLiveFrame({ frame: "queue", session_id: "cs_x", action: "enqueue", queued_count: 1, item: item("qu_9") });
    const { frames, emit } = collect();
    sync.applySnapshot([item("qu_9")], emit);
    expect(frames).toEqual([]);
  });
});

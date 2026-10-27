// 队列快照同步（api.md §4.2h / §7：queue 帧不进断线补洞序列，重连后以
// GET …/queue 的当前快照重建队列视图）。每个实例绑定一个会话。
//
// 两种用法：
// - resetSnapshot：重连 / 首次订阅后整体重建——重置内部状态，对每条 item
//   发 enqueue 帧（消费方按快照重建队列视图）；
// - applySnapshot：稳态轮询的增量比对——发最小 diff 帧（enqueue / withdraw /
//   prefer），并返回消失的 queue_id 列表，供轮询通道尝试与出队产生的新 turn
//   配对成 dequeue 帧（queue_id → turn_id 映射的唯一出现点是 WS 的 dequeue
//   帧；轮询通道没有这个帧，只能靠配对还原）。

import type { QueueItem } from "../api/types";
import type { QueueFrame } from "./frames";

export class QueueSnapshotSync {
  private items: QueueItem[] = [];
  private preferredId: string | null = null;

  constructor(private readonly sessionId: string) {}

  /** 当前快照（测试与断言用）。 */
  snapshot(): QueueItem[] {
    return this.items;
  }

  private frame(partial: Omit<QueueFrame, "frame" | "session_id">): QueueFrame {
    return { frame: "queue", session_id: this.sessionId, ...partial };
  }

  /** 重置并整体重建：对每条 item 发 enqueue 帧（FIFO 顺序）。 */
  resetSnapshot(items: QueueItem[], emit: (frame: QueueFrame) => void): void {
    this.items = [...items];
    this.preferredId = items.find((item) => item.preferred)?.queue_id ?? null;
    for (const item of items) {
      emit(this.frame({ action: "enqueue", queued_count: items.length, item }));
    }
  }

  /** 稳态增量比对：发最小 diff 帧，返回消失的 queue_id 列表。 */
  applySnapshot(items: QueueItem[], emit: (frame: QueueFrame) => void): string[] {
    const previous = new Map(this.items.map((item) => [item.queue_id, item]));
    const removed: string[] = [];
    const nextIds = new Set(items.map((item) => item.queue_id));

    for (const old of this.items) {
      if (!nextIds.has(old.queue_id)) {
        removed.push(old.queue_id);
      }
    }

    for (const item of items) {
      if (!previous.has(item.queue_id)) {
        emit(this.frame({ action: "enqueue", queued_count: items.length, item }));
      }
    }

    for (const queueId of removed) {
      // 默认按 withdraw 发；调用方若能配对到出队产生的新 turn，会改发 dequeue
      emit(this.frame({ action: "withdraw", queued_count: items.length, queue_id: queueId }));
    }

    const nextPreferred = items.find((item) => item.preferred)?.queue_id ?? null;
    if (nextPreferred !== this.preferredId && nextPreferred !== null) {
      emit(this.frame({ action: "prefer", queued_count: items.length, queue_id: nextPreferred }));
    }

    this.items = [...items];
    this.preferredId = nextPreferred;
    return removed;
  }

  /**
   * 回灌一条实时 queue 帧（WS 通道用）：让内部状态跟上帧流，
   * 否则下一轮快照比对会把已发过 prefer / withdraw 的变化再发一遍。
   * 只维护状态，不发帧——帧本身已经发出去了。
   */
  noteLiveFrame(frame: QueueFrame): void {
    switch (frame.action) {
      case "enqueue":
        if (frame.item && !this.items.some((item) => item.queue_id === frame.item?.queue_id)) {
          this.items = [...this.items, frame.item];
        }
        break;
      case "dequeue":
      case "withdraw":
        this.items = this.items.filter((item) => item.queue_id !== frame.queue_id);
        if (this.preferredId === frame.queue_id) {
          this.preferredId = null;
        }
        break;
      case "prefer":
        this.preferredId = frame.queue_id ?? null;
        break;
    }
  }
}

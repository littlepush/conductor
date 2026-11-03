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

  /**
   * 重置并整体重建：发一帧 snapshot（整体替换，顺序 = 服务端 FIFO 权威顺序）。
   * 逐条 enqueue 追加的旧做法在本地丢过部分条目后会把顺序排错（2026-11-03
   * 用户反馈：自愈补回后最后输入的排到了第一条）。
   */
  resetSnapshot(items: QueueItem[], emit: (frame: QueueFrame) => void): void {
    this.items = [...items];
    this.preferredId = items.find((item) => item.preferred)?.queue_id ?? null;
    emit(this.frame({ action: "snapshot", queued_count: items.length, items }));
  }

  /**
   * 稳态增量比对：结构有变化（新增 / 消失）时发一帧 snapshot 整体替换（顺序
   * 权威，同时覆盖本地丢过部分条目的对账场景）；仅优先级变化发 prefer 帧。
   * 返回消失的 queue_id 列表，供轮询通道尝试与出队产生的新 turn 配对成
   * dequeue 帧（queue_id → turn_id 映射的唯一出现点是 WS 的 dequeue 帧；
   * 轮询通道没有这个帧，只能靠配对还原）。
   */
  applySnapshot(items: QueueItem[], emit: (frame: QueueFrame) => void): string[] {
    const previous = new Map(this.items.map((item) => [item.queue_id, item]));
    const removed: string[] = [];
    const nextIds = new Set(items.map((item) => item.queue_id));

    for (const old of this.items) {
      if (!nextIds.has(old.queue_id)) {
        removed.push(old.queue_id);
      }
    }

    const added = items.filter((item) => !previous.has(item.queue_id));
    const nextPreferred = items.find((item) => item.preferred)?.queue_id ?? null;

    if (added.length > 0 || removed.length > 0) {
      emit(this.frame({ action: "snapshot", queued_count: items.length, items }));
    } else if (nextPreferred !== this.preferredId && nextPreferred !== null) {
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

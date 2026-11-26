

//








import type { QueueItem } from "../api/types";
import type { QueueFrame } from "./frames";

export class QueueSnapshotSync {
  private items: QueueItem[] = [];
  private preferredId: string | null = null;

  constructor(private readonly sessionId: string) {}


  snapshot(): QueueItem[] {
    return this.items;
  }

  private frame(partial: Omit<QueueFrame, "frame" | "session_id">): QueueFrame {
    return { frame: "queue", session_id: this.sessionId, ...partial };
  }






  resetSnapshot(items: QueueItem[], emit: (frame: QueueFrame) => void): void {
    this.items = [...items];
    this.preferredId = items.find((item) => item.preferred)?.queue_id ?? null;
    emit(this.frame({ action: "snapshot", queued_count: items.length, items }));
  }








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

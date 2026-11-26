

//







import type { StoredEvent } from "../api/types";

export class EventDeduper {





  private static readonly SEEN_CAP = 10000;

  private readonly seen = new Set<string>();
  private maxSeq = 0;


  private addSeen(eventId: string): void {
    this.seen.add(eventId);
    if (this.seen.size > EventDeduper.SEEN_CAP) {
      const oldest = this.seen.values().next().value;
      if (oldest !== undefined) {
        this.seen.delete(oldest);
      }
    }
  }


  noteLive(eventId: string): boolean {
    if (this.seen.has(eventId)) {
      return false;
    }
    this.addSeen(eventId);
    return true;
  }


  has(eventId: string): boolean {
    return this.seen.has(eventId);
  }


  mergeBackfill(events: StoredEvent[]): StoredEvent[] {
    const fresh: StoredEvent[] = [];
    let batchMax = this.maxSeq;
    for (const event of events) {


      batchMax = Math.max(batchMax, event.seq);
      if (this.seen.has(event.event_id)) {
        continue;
      }
      this.addSeen(event.event_id);
      fresh.push(event);
    }
    this.maxSeq = batchMax;
    fresh.sort((a, b) => a.seq - b.seq);
    return fresh;
  }


  get afterSeq(): number {
    return this.maxSeq;
  }


  get size(): number {
    return this.seen.size;
  }
}

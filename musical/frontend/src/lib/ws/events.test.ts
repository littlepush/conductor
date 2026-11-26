

import { describe, expect, it } from "vitest";

import type { StoredEvent } from "../api/types";
import { EventDeduper } from "./events";

function event(seq: number, eventId: string): StoredEvent {
  return { seq, event_id: eventId, turn_id: "tn_x", session_id: "cs_x", event: "message_chunk", ts: "", payload: {} };
}

describe("documented behavior", () => {
  it("when frame: duplicate event_id discard silently", () => {
    const deduper = new EventDeduper();
    expect(deduper.noteLive("e1")).toBe(true);
    expect(deduper.noteLive("e1")).toBe(false);
    expect(deduper.noteLive("e2")).toBe(true);
  });

  it("input follow seq return new", () => {
    const deduper = new EventDeduper();
    const fresh = deduper.mergeBackfill([event(3, "e3"), event(1, "e1"), event(2, "e2")]);
    expect(fresh.map((item) => item.seq)).toEqual([1, 2, 3]);
  });

  it("fill gap and when duplicate event_id return", () => {
    const deduper = new EventDeduper();
    deduper.noteLive("e2");
    const fresh = deduper.mergeBackfill([event(1, "e1"), event(2, "e2"), event(3, "e3")]);
    expect(fresh.map((item) => item.event_id)).toEqual(["e1", "e3"]);
  });

  it("when received e1,e3(e2), fill gap after_seq from 0", () => {
    const deduper = new EventDeduper();
    deduper.noteLive("e1");
    deduper.noteLive("e3");

    expect(deduper.afterSeq).toBe(0);
    const fresh = deduper.mergeBackfill([event(1, "e1"), event(2, "e2"), event(3, "e3")]);
    expect(fresh.map((item) => item.event_id)).toEqual(["e2"]);
    expect(deduper.afterSeq).toBe(3);
  });

  it("seq, under after_seq only", () => {
    const deduper = new EventDeduper();
    deduper.mergeBackfill([event(5, "e5"), event(7, "e7")]);
    expect(deduper.afterSeq).toBe(7);
    const fresh = deduper.mergeBackfill([event(6, "e6"), event(7, "e7"), event(8, "e8")]);
    expect(fresh.map((item) => item.event_id)).toEqual(["e6", "e8"]);
  });

  it("(server resend) discard silently", () => {
    const deduper = new EventDeduper();
    deduper.mergeBackfill([event(1, "e1")]);
    expect(deduper.mergeBackfill([event(1, "e1")])).toEqual([]);
  });

  it("seen FIFO id after resend only (idempotent)", () => {
    const deduper = new EventDeduper();

    for (let i = 0; i < 10000; i += 1) {
      deduper.noteLive(`e${i}`);
    }
    expect(deduper.size).toBe(10000);
    expect(deduper.has("e0")).toBe(true);

    expect(deduper.noteLive("e_new")).toBe(true);
    expect(deduper.size).toBe(10000);
    expect(deduper.has("e0")).toBe(false);
    expect(deduper.has("e1")).toBe(true);

    expect(deduper.noteLive("e0")).toBe(true);
    expect(deduper.size).toBe(10000);
  });
});

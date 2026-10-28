// 事件去重的 vitest：乱序 / 重复 / 缺口序列（api.md §7 补洞口径）。

import { describe, expect, it } from "vitest";

import type { StoredEvent } from "../api/types";
import { EventDeduper } from "./events";

function event(seq: number, eventId: string): StoredEvent {
  return { seq, event_id: eventId, turn_id: "tn_x", session_id: "cs_x", event: "message_chunk", ts: "", payload: {} };
}

describe("EventDeduper", () => {
  it("实时帧：重复 event_id 安静丢弃", () => {
    const deduper = new EventDeduper();
    expect(deduper.noteLive("e1")).toBe(true);
    expect(deduper.noteLive("e1")).toBe(false);
    expect(deduper.noteLive("e2")).toBe(true);
  });

  it("补洞翻页：乱序输入按 seq 升序返回新增", () => {
    const deduper = new EventDeduper();
    const fresh = deduper.mergeBackfill([event(3, "e3"), event(1, "e1"), event(2, "e2")]);
    expect(fresh.map((item) => item.seq)).toEqual([1, 2, 3]);
  });

  it("补洞与实时重叠：重复的 event_id 不再返回", () => {
    const deduper = new EventDeduper();
    deduper.noteLive("e2");
    const fresh = deduper.mergeBackfill([event(1, "e1"), event(2, "e2"), event(3, "e3")]);
    expect(fresh.map((item) => item.event_id)).toEqual(["e1", "e3"]);
  });

  it("缺口序列：实时收到 e1、e3（e2 断线期间漏掉），补洞 after_seq 从 0 拉齐", () => {
    const deduper = new EventDeduper();
    deduper.noteLive("e1");
    deduper.noteLive("e3");
    // 重连后 after_seq=0（实时帧不推进游标），e2 缺口被填上
    expect(deduper.afterSeq).toBe(0);
    const fresh = deduper.mergeBackfill([event(1, "e1"), event(2, "e2"), event(3, "e3")]);
    expect(fresh.map((item) => item.event_id)).toEqual(["e2"]);
    expect(deduper.afterSeq).toBe(3);
  });

  it("游标推进到已见最大 seq，下一轮 after_seq 只拉增量", () => {
    const deduper = new EventDeduper();
    deduper.mergeBackfill([event(5, "e5"), event(7, "e7")]);
    expect(deduper.afterSeq).toBe(7);
    const fresh = deduper.mergeBackfill([event(6, "e6"), event(7, "e7"), event(8, "e8")]);
    expect(fresh.map((item) => item.event_id)).toEqual(["e6", "e8"]);
  });

  it("重复补洞（服务端重发）安静丢弃", () => {
    const deduper = new EventDeduper();
    deduper.mergeBackfill([event(1, "e1")]);
    expect(deduper.mergeBackfill([event(1, "e1")])).toEqual([]);
  });

  it("seen 集合 FIFO 封顶：最老 id 被挤出后重发只多收一次（幂等）", () => {
    const deduper = new EventDeduper();
    // 注满上限（10000）：e0 最老
    for (let i = 0; i < 10000; i += 1) {
      deduper.noteLive(`e${i}`);
    }
    expect(deduper.size).toBe(10000);
    expect(deduper.has("e0")).toBe(true);
    // 再来一条：e0 被挤出，集合大小不回涨
    expect(deduper.noteLive("e_new")).toBe(true);
    expect(deduper.size).toBe(10000);
    expect(deduper.has("e0")).toBe(false);
    expect(deduper.has("e1")).toBe(true);
    // 被挤出的 e0 重发 → 当成新事件多收一次（消费方按键更新，无害）
    expect(deduper.noteLive("e0")).toBe(true);
    expect(deduper.size).toBe(10000);
  });
});

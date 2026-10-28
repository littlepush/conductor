// 事件去重与补洞游标（api.md §7 断线补洞口径：先订阅、再拉历史，
// 客户端按 event_id 去重合并；服务端不做补发游标）。
//
// 关键口径：
// - 实时帧（WS event 帧）只有 event_id、没有 seq：只登记去重，不推进游标——
//   这样断线重连后 after_seq 仍会重拉到这些事件，缺口（漏掉的中间事件）
//   由补洞翻页填齐，重复部分被 seen 集合挡住；
// - 补洞翻页（GET …/events?after_seq=）返回的事件带 seq：去重后推进游标，
//   返回值按 seq 升序（输入可能乱序、可能重复）。

import type { StoredEvent } from "../api/types";

export class EventDeduper {
  // seen 集合上限：FIFO 封顶。长会话的 event_id 无限增长会把集合顶成内存
  // 泄漏；到达上限后最老的 id 被挤出——补洞 / 重连重发到被挤出的远古 id
  // 会被当成新事件多收一次，而消费方对事件帧是按键更新（tool_call 按
  // tool_call_id 快照、chunk 按消息累积、human_request 按 request_id），
  // 多收一次幂等无害（U2 审阅结论）。
  private static readonly SEEN_CAP = 10000;

  private readonly seen = new Set<string>();
  private maxSeq = 0;

  /** 登记一条 event_id：超过上限时挤出最老的一条（Set 迭代序 = 插入序）。 */
  private addSeen(eventId: string): void {
    this.seen.add(eventId);
    if (this.seen.size > EventDeduper.SEEN_CAP) {
      const oldest = this.seen.values().next().value;
      if (oldest !== undefined) {
        this.seen.delete(oldest);
      }
    }
  }

  /** 登记一条实时帧事件：event_id 已见过返回 false（重复帧安静丢弃）。 */
  noteLive(eventId: string): boolean {
    if (this.seen.has(eventId)) {
      return false;
    }
    this.addSeen(eventId);
    return true;
  }

  /** 实时帧是否已登记（测试与断言用）。 */
  has(eventId: string): boolean {
    return this.seen.has(eventId);
  }

  /** 合并补洞翻页拉回来的历史事件：去重 + 按 seq 升序返回新增事件。 */
  mergeBackfill(events: StoredEvent[]): StoredEvent[] {
    const fresh: StoredEvent[] = [];
    let batchMax = this.maxSeq;
    for (const event of events) {
      // 游标按整批响应的最大 seq 推进：这批是服务端 after_seq 之后的连续段，
      // 重复事件不代表存在缺口（它们本来就在这一段里）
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

  /** 补洞游标：下次 GET …/events?after_seq= 的参数。 */
  get afterSeq(): number {
    return this.maxSeq;
  }

  /** 已登记事件数（测试用）。 */
  get size(): number {
    return this.seen.size;
  }
}

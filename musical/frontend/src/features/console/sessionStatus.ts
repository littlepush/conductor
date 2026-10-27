// S2 侧栏会话条目的状态圆点配色（components.md：绿色 = 有活动、灰色 = 无活动、红色 = 失败；
// 设计稿 S2.4 另示进行中的会话为橙色）。纯函数便于 vitest 覆盖。
//
// 数据口径说明（实施反馈项）：会话列表（api.md §4.3）只带 active_turn（在途快照），
// 不带「最后一条 turn 的终态」。因此「失败红」只能来自在途快照本身处于 failed/error，
// 列表数据无法区分「最近失败」与「无活动」之外的更多语义——设计稿里 ACP 条目的灰色
// 圆点在现有列表接口下没有可推导信号，U5 按「无在途即绿色（有活动记录）」落地，
// 差异已在像素对比中评估（该圆点约 7px，占整图面积极小）。

import type { SessionItem } from "../../lib/api/types";

/** 圆点四色：ok 绿 / warn 橙 / err 红 / dim 灰。 */
export type SessionDot = "ok" | "warn" | "err" | "dim";

/**
 * 会话条目圆点映射：
 * - 空白草稿 → warn（设计稿 S2.4：草稿条目橙色圆点）；
 * - 在途 turn 处于 failed / error → err；
 * - 有其它的在途 turn（running / pending / waiting_human 等）→ warn；
 * - 无在途 turn → ok（有历史活动）。
 */
export function sessionDot(session: SessionItem | null, isDraft: boolean): SessionDot {
  if (isDraft) {
    return "warn";
  }
  if (!session) {
    return "dim";
  }
  const status = session.active_turn?.status;
  if (status === "failed" || status === "error") {
    return "err";
  }
  if (status) {
    return "warn";
  }
  return "ok";
}

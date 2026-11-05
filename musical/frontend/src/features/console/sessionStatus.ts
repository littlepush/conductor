// S2 侧栏会话条目的状态圆点配色（components.md：绿色 = 有活动、灰色 = 无活动、红色 = 失败；
// 设计稿 S2.4 另示进行中的会话为橙色）。纯函数便于 vitest 覆盖。
//
// 数据口径（api.md §4.3，Issue #12）：列表项带 last_turn_status（该会话最新一条 turn 的
// status，服务端权威读数）——有在途即在途 turn 的 status，无在途即最后一条终态 turn 的
// status。圆点推导优先读它：终态 failed 不再被「无在途」推导回绿色（失败回绿修复）。
// 老版本 podium 不返回该字段（undefined），退回 active_turn 在途快照的旧口径作为备用。
//
// 未读蓝点（2026-11-06 用户需求，状态源见 stores/unreadSessions.ts）：turn 在后台
// 收工但输出没看过时，绿色是常态收工色、没有提示性，改用 info 蓝点替代。蓝点只
// 覆盖「本来是绿色」的形态：在途橙、失败红提示性更强不覆盖；取消灰是用户自己
// 触发的动作，不存在「没看到」，也不覆盖。

import type { SessionItem } from "../../lib/api/types";

/** 圆点五色：ok 绿 / warn 橙 / err 红 / dim 灰 / info 蓝（有更新未读）。 */
export type SessionDot = "ok" | "warn" | "err" | "dim" | "info";

/**
 * 会话条目圆点映射：
 * - 空白草稿 → warn（设计稿 S2.4：草稿条目橙色圆点）；
 * - 最新 turn 状态为 failed / error / incomplete（异常收尾，含进程重启未完成）→ err；
 * - 最新 turn 状态为 pending / running / waiting_human（在途）→ warn；
 * - 最新 turn 状态为 completed（终态收工）→ ok；
 * - 最新 turn 状态为 cancelled（用户主动取消，无活动也不再进行）→ dim（灰色，
 *   Issue #53：绿色表示「有活动」，取消后的会话不应再亮绿）；
 * - 无 turn（或老服务端连备用口径也无在途）→ ok（有历史活动）。
 *
 * unread（可选，默认 false）：会话有更新但没看过（stores/unreadSessions.ts 差分
 * 得出）。此时本来是绿色的收工态改回 info 蓝点；其余色保持原样。
 */
export function sessionDot(session: SessionItem | null, isDraft: boolean, unread = false): SessionDot {
  if (isDraft) {
    return "warn";
  }
  let dot: SessionDot;
  if (!session) {
    dot = "dim";
  } else {
    // 优先服务端权威字段；老服务端无该字段时退回在途快照备用口径
    const status = session.last_turn_status ?? session.active_turn?.status;
    if (status === "failed" || status === "error" || status === "incomplete") {
      dot = "err";
    } else if (status === "completed") {
      dot = "ok";
    } else if (status === "cancelled") {
      // 用户主动取消：终态且无后续活动，绿色（有活动）不再适用，改灰色
      dot = "dim";
    } else if (status) {
      // pending / running / waiting_human：在途一律橙色
      dot = "warn";
    } else {
      dot = "ok";
    }
  }
  // 未读只替代「本来是绿色」：绿=收工无活动，正是新内容容易被淹没的形态
  if (unread && dot === "ok") {
    return "info";
  }
  return dot;
}

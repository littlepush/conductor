// 会话未读标记（2026-11-06 用户需求）：turn 执行期间切到了别的会话，原会话
// 随后在后台收工——侧栏圆点只跟 last_turn_status 走的话，这时变绿，绿色是
// 常态收工色，起不到「有新输出没看过」的提示作用。本 store 在浏览器里补一个
// 「未读」标记：不是当前打开的会话、元数据 updated_at 和上次看到的不一样，
// 就算未读（侧栏据此把绿点换成蓝点，见 sessionStatus.ts）；把路由切回该会话
// 即视为已读。
//
// 数据源与调用时机：侧栏每台服务器的会话元数据查询（Sidebar.tsx，15s 轮询 +
// 动作后失效）。sync 在元数据快照或路由变化时调用，纯本地差分，不发任何请求。
// 元数据没变就代表会话没动过，所以 turn 收工后蓝点最迟在下一轮轮询出现
//（≤15s），本期不做 WS 推送改动。
//
// 口径与边界（刻意缩小的范围，留档）：
// - 内存态、不持久化保存：刷新页面 / 换浏览器后重新记录基线（首帧快照全部
//   视为已读）。蓝点提示的是「本次使用期间错过的更新」；跨刷新、跨设备的
//   已读记录需要服务端保存，本期不做；
// - updated_at 只比「变没变」（字符串全等），不比先后：同一服务端产出格式
//   一致，变化即未读，不依赖两端时钟；
// - 蓝点只在圆点本来是绿色（completed / 无活动）时生效：在途橙、等待橙环、
//   失败红本身提示性更强，用户主动取消的灰不掺入（取消是用户自己触发的动作）；
// - 只在桌面侧栏（S2）接入。移动端两个列表是全量会话浏览（含未打开的会话），
//   「已读」语义不同，待后续单独接；
// - 未读状态按 (serverId, sessionId) 维护；会话从快照消失（侧栏 × 移除 /
//   服务器删除）时连带清掉记录，避免残留。

import { create } from "zustand";

/** sync 输入的一台服务器会话元数据快照（只用到 id 与 updated_at）。 */
export interface UnreadSnapshotItem {
  sessionId: string;
  updatedAt: string;
}

interface UnreadSessionsState {
  /**
   * 各会话键最后一次「已读」时看到的 updated_at（key = serverId + "/" +
   * sessionId）。这是唯一的状态源：未读与否在读取时派生（isUnread），
   * 不单独存未读集合，避免两份数据对不上。
   */
  seenAt: Record<string, string>;
  /**
   * 差分入口：Sidebar 在元数据快照或路由（当前打开会话）变化时调用。
   * - 当前打开的会话：seenAt 对齐快照的 updated_at，恒为已读；
   * - 其余会话：首次出现（首帧基线）视为已读并记录；之后快照的 updated_at
   *   与记录不同即未读（读取时派生，这里只维护 seenAt）；
   * - 快照里已消失的会话：连带清掉记录；
   * - 内容没变化时不触发更新（浅比较相同就整体跳过 set），调用方 effect 常
   *   跑也不会形成渲染循环。
   */
  sync: (snapshots: Record<string, UnreadSnapshotItem[]>, openKey: string | null) => void;
}

/** 同一 (serverId, sessionId) 的键（与 openedSessions 的 itemKey 拼法一致）。 */
export function unreadItemKey(serverId: string, sessionId: string): string {
  return `${serverId}/${sessionId}`;
}

/**
 * 派生判断：该会话是否未读。有过已读记录、且记录的 updated_at 和当前快照
 * 不一样，就是未读；从没记录过（首帧基线）视为已读。
 */
export function isUnread(seenAt: Record<string, string>, key: string, updatedAt: string): boolean {
  const seen = seenAt[key];
  return seen !== undefined && seen !== updatedAt;
}

/** 两份 seenAt 记录是否内容一致（键集合与值都相同）。 */
function sameSeenAt(a: Record<string, string>, b: Record<string, string>): boolean {
  const aKeys = Object.keys(a);
  if (aKeys.length !== Object.keys(b).length) {
    return false;
  }
  return aKeys.every((key) => a[key] === b[key]);
}

export const useUnreadSessionsStore = create<UnreadSessionsState>((set, get) => ({
  seenAt: {},

  sync: (snapshots, openKey) => {
    const prev = get().seenAt;
    const seenAt: Record<string, string> = {};
    for (const [serverId, items] of Object.entries(snapshots)) {
      for (const item of items) {
        const key = unreadItemKey(serverId, item.sessionId);
        if (key === openKey) {
          // 正在看：以当前快照为准记已读。哪怕元数据还没刷新到最新，
          // 后续轮询快照变化时这条规则也会持续对齐；已读的会话不会被
          // 后续快照改回未读。
          seenAt[key] = item.updatedAt;
          continue;
        }
        const seen = prev[key];
        if (seen === undefined) {
          // 首帧基线：store 没有这个会话的历史，视为已读，不标未读
          seenAt[key] = item.updatedAt;
          continue;
        }
        seenAt[key] = seen;
      }
    }
    if (sameSeenAt(prev, seenAt)) {
      return;
    }
    set({ seenAt });
  },
}));

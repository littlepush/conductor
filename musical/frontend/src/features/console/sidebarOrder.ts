// 侧栏条目排序（2026-11-06 用户反馈定稿）：按「最后输入时间」倒排——排序键取
// 服务端元数据的 last_turn_created_at（最新一条 turn 的发布时刻 = 最后一次给该
// 会话输入的时间；turn 结束不刷新它，api.md §4.3）。只有新输入才把会话排到最
// 前，turn 自己结束、点击切换已登记会话都不改变位置（2026-11-03 口径保留）。
//
// 两个备用口径：
// - 从未输入过的会话（无 turn / last_turn_created_at 为 null）退回打开时间
//   openedAt——刚打开的会话排最前（延续「新打开的会话插入列表顶部」），老清
//   单里没输入过的按打开时间排在有输入条目之后；
// - 老版本 podium 不返回 last_turn_created_at（undefined）：整列退回打开时间
//   倒排，即升级前的顺序。

import type { SessionItem as SessionItemData } from "../../lib/api/types";

/** 侧栏条目 = 已打开清单的一条登记 + 它的元数据（元数据可能还没拉到，为 null）。 */
export interface SidebarEntryItem {
  entry: { serverId: string; sid: string; openedAt: string };
  meta: SessionItemData | null;
}

/** 排序键：最后输入时间（最新 turn 发布时刻），没有输入过的会话退回打开时间。 */
export function sidebarSortKey(item: SidebarEntryItem): string {
  return item.meta?.last_turn_created_at ?? item.entry.openedAt;
}

/** 按最后输入时间倒排（晚的在上）。键相同时保持原相对顺序（排序稳定），不改入参。 */
export function sortByLastInputDesc<T extends SidebarEntryItem>(items: T[]): T[] {
  return [...items].sort((a, b) => {
    const keyA = sidebarSortKey(a);
    const keyB = sidebarSortKey(b);
    return keyA < keyB ? 1 : keyA > keyB ? -1 : 0;
  });
}

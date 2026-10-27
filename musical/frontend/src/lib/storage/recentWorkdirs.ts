// conductor.recentWorkdirs 键位的读写（方案 §3.3-③）：S1 最近使用行与
// workdir 补全（S1.2）的数据来源；上限 20 条，最新在前。

import { readJson, unwrapItems, wrapItems, writeJson } from "./json";
import { RECENT_WORKDIRS_KEY } from "./keys";

export interface RecentWorkdir {
  serverId: string;
  workdir: string;
  /** ISO 8601 时间，最近使用时刻 */
  usedAt: string;
}

function isRecentWorkdir(value: unknown): value is RecentWorkdir {
  if (typeof value !== "object" || value === null) {
    return false;
  }
  const item = value as Partial<RecentWorkdir>;
  return (
    typeof item.serverId === "string" &&
    typeof item.workdir === "string" &&
    typeof item.usedAt === "string"
  );
}

/** 最近使用条数上限（§3.3-③） */
export const RECENT_WORKDIRS_LIMIT = 20;

/** 读最近使用列表：坏数据返回空数组。 */
export function loadRecentWorkdirs(): RecentWorkdir[] {
  return unwrapItems(readJson<unknown>(RECENT_WORKDIRS_KEY, null), isRecentWorkdir) ?? [];
}

/** 写入前统一裁剪到上限（防御外部写入超标的数据）。 */
function clamp(items: RecentWorkdir[]): RecentWorkdir[] {
  return items.slice(0, RECENT_WORKDIRS_LIMIT);
}

/** 登记一次使用：同服务器同路径去重置顶，超出上限截断。 */
export function touchRecentWorkdir(entry: RecentWorkdir): RecentWorkdir[] {
  const rest = loadRecentWorkdirs().filter(
    (item) => !(item.serverId === entry.serverId && item.workdir === entry.workdir),
  );
  const next = clamp([entry, ...rest]);
  writeJson(RECENT_WORKDIRS_KEY, wrapItems(next));
  return next;
}

/** 整体写入（调用方自己排好序）。 */
export function saveRecentWorkdirs(items: RecentWorkdir[]): void {
  writeJson(RECENT_WORKDIRS_KEY, wrapItems(clamp(items)));
}

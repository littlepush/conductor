// S1.2 workdir 补全浮层的匹配逻辑（纯函数，vitest 覆盖）。
// 走查批 G8 定稿：候选两组——本地最近记录（置顶展示）+ 服务器目录候选
// （podium 目录列举接口按输入前缀的父目录取子目录，只列目录；
// 接口未就绪 / 失败时该组整体隐藏，只剩本地组）。

import type { RecentWorkdir } from "../../lib/storage/recentWorkdirs";

/** 大小写不敏感的子串匹配；输入为空返回空（空输入不弹补全，BROWSE 走全量列表）。 */
export function filterRecents(recents: RecentWorkdir[], input: string): RecentWorkdir[] {
  const query = input.trim().toLowerCase();
  if (!query) return [];
  // 与某条记录完全相同时不再提示（S1 定稿：整路径入完不出现浮层，S1.2 的部分输入才出现）
  return recents.filter((item) => item.workdir.toLowerCase().includes(query) && item.workdir.toLowerCase() !== query);
}

/** BROWSE 降级形态（§4.6）：不过滤，全量最近记录，最新在前。 */
export function listAllRecents(recents: RecentWorkdir[]): RecentWorkdir[] {
  return recents;
}

/** 补全浮层脚注（走查批 G8 定稿口径）。 */
export function completionNote(matched: number, serverDirsAvailable: boolean): string {
  return serverDirsAvailable
    ? "candidates = server directories (dirs only) · local recents pinned on top"
    : `${matched} local recents matched · server directory listing unavailable`;
}

/**
 * 输入前缀的父目录（服务器目录列举的查询路径）：取最后一段之前的部分。
 * "~/Projects/con" → "~/Projects"；没有分隔符（根别名输入中）返回 null（不查）。
 */
export function parentDirectoryOf(input: string): string | null {
  const trimmed = input.trim();
  const slash = trimmed.lastIndexOf("/");
  if (slash <= 0) return null;
  return trimmed.slice(0, slash);
}

/** 输入前缀的最后一段（对目录候选做大小写不敏感的前缀过滤）。 */
export function lastSegmentOf(input: string): string {
  const trimmed = input.trim();
  const slash = trimmed.lastIndexOf("/");
  return slash >= 0 ? trimmed.slice(slash + 1).toLowerCase() : trimmed.toLowerCase();
}

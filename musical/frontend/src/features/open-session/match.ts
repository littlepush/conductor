// S1.2 workdir 补全浮层的匹配逻辑（纯函数，vitest 覆盖）。
// 来源是浏览器本地最近使用记录（conductor.recentWorkdirs，上限 20 条），
// 服务端没有文件系统接口——浮层脚注 "podium has no FS API · history only" 说的就是这个。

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

/** 补全浮层脚注："{n} local recents matched · podium has no FS API · history only"。 */
export function completionNote(matched: number): string {
  return `${matched} local recents matched · podium has no FS API · history only`;
}

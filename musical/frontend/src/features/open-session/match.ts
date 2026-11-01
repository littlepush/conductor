// S1.2 workdir 补全浮层的匹配逻辑（纯函数，vitest 覆盖）。
// 走查批 G8 定稿：候选两组——本地最近记录（置顶展示）+ 服务器目录候选
// （podium GET /api/fs 按输入前缀的父目录取子目录，只列目录；
// 接口失败时该组整体隐藏，只剩本地组）。
// 边角规则：一级绝对路径（"/ho"）查文件系统根；单独的 "~" 查家目录；
// 候选拼接用 joinDirPath，根目录下不出现 "//" 双斜杠。
// 相对路径输入（如 "projects/go"）会按父目录查询，服务端用
// abspath + expanduser 归一化（按 podium 进程当前工作目录解释）——
// 与会话创建时 workdir 的处理同一套，所以补全和实际打开的目录一致。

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
 * "~/Projects/con" → "~/Projects"；
 * 一级绝对路径（如 "/ho"）→ "/"（查文件系统根，配合前缀过滤出 /home 等）；
 * 单独的 "~" → "~"（查家目录，最后一段为空 = 全量列家目录子目录）；
 * "~x" 形式（家目录下的别名尚未输入完整）返回 null（不做猜测式补全）；
 * 没有分隔符的相对输入（如 "proj"）返回 null（不查）。
 */
export function parentDirectoryOf(input: string): string | null {
  const trimmed = input.trim();
  if (trimmed === "~") return "~";
  const slash = trimmed.lastIndexOf("/");
  if (slash === 0) return trimmed.startsWith("/") ? "/" : null;
  if (slash < 0) return null;
  return trimmed.slice(0, slash);
}

/** 输入前缀的最后一段（对目录候选做大小写不敏感的前缀过滤）；单独的 "~" 没有最后一段，返回空（全量列家目录）。 */
export function lastSegmentOf(input: string): string {
  const trimmed = input.trim();
  if (trimmed === "~") return "";
  const slash = trimmed.lastIndexOf("/");
  return slash >= 0 ? trimmed.slice(slash + 1).toLowerCase() : trimmed.toLowerCase();
}

/**
 * 候选路径的规范拼接：parentDir 为根 "/" 时直接拼 "/name"，其余拼 "parent/name"，
 * 避免出现 "//home" 这类双斜杠。
 */
export function joinDirPath(parentDir: string, name: string): string {
  return parentDir === "/" ? `/${name}` : `${parentDir}/${name}`;
}

// 数字与时间的显示格式化纯函数：S3.4 / S3.5 页面的数值呈现（token 计数、
// 百分比、metadata generated_at）。纯函数便于 vitest 覆盖。

/** token 计数的缩略显示：1420000 → "1.42M"，812000 → "812K"，不足 1000 原样。 */
export function formatTokenCount(value: number): string {
  const abs = Math.abs(value);
  if (abs >= 1_000_000) {
    return `${trimDecimals(value / 1_000_000)}M`;
  }
  if (abs >= 1_000) {
    return `${trimDecimals(value / 1_000)}K`;
  }
  return String(value);
}

/** 保留至多两位小数并去掉尾零：1.50 → "1.5"，1.00 → "1"。 */
function trimDecimals(value: number): string {
  return value.toFixed(2).replace(/\.?0+$/, "");
}

/** 环比百分数取整显示（截断，设计稿示例 18.5 → "18"）；null（上一个窗口无数）返回 null。 */
export function formatDeltaPct(deltaPct: number | null): string | null {
  if (deltaPct === null) return null;
  return String(Math.trunc(deltaPct));
}

/** 两位数字补零：5 → "05"。 */
function pad2(value: number): string {
  return String(value).padStart(2, "0");
}

/** Date → 本地时区 "2026-10-20 16:02"（withSeconds 为 true 时再补秒位 ":05"）。 */
function localDateTime(date: Date, withSeconds: boolean): string {
  const ymd = `${date.getFullYear()}-${pad2(date.getMonth() + 1)}-${pad2(date.getDate())}`;
  const hm = `${pad2(date.getHours())}:${pad2(date.getMinutes())}`;
  return `${ymd} ${hm}${withSeconds ? `:${pad2(date.getSeconds())}` : ""}`;
}

/**
 * metadata generated_at → "2026-10-20 16:02"（取到分钟，T 换空格）。
 * 2026-11-07 时区修复：服务端返回的是 UTC（带 Z）字符串，之前直接 slice
 * 截断等于把 UTC 时钟原样打印，在 UTC+8 机器上比本地慢 8 小时；改为
 * new Date 解析后按浏览器本地时区显示。解析失败的字符串回退为截断原样。
 */
export function formatGeneratedAt(iso: string): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) {
    return iso.slice(0, 16).replace("T", " ");
  }
  return localDateTime(date, false);
}

/**
 * ISO 时间 → 本地时区 "2026-11-07 16:30:45"（到秒）。控制台 started 字段与
 * 工具行 tooltip 用；同样是 2026-11-07 时区修复的一部分，UTC 输入不再原样打印。
 */
export function formatDateTimeWithSeconds(iso: string): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) {
    return iso.slice(0, 19).replace("T", " ");
  }
  return localDateTime(date, true);
}

/** 会话列表时间 → "10-25 14:02"（S1.1 历史行右侧，月-日 时:分）。 */
export function formatSessionTime(iso: string): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) {
    return iso.slice(5, 16).replace("T", " ");
  }
  const mm = pad2(date.getMonth() + 1);
  const dd = pad2(date.getDate());
  const hh = pad2(date.getHours());
  const mi = pad2(date.getMinutes());
  return `${mm}-${dd} ${hh}:${mi}`;
}

/** 在途时长（毫秒）→ "01:12"（S3.1 在途 turn 行右侧；超一小时 "1:02:03"）。 */
export function formatElapsed(ms: number): string {
  const totalSeconds = Math.max(0, Math.floor(ms / 1000));
  const hours = Math.floor(totalSeconds / 3600);
  const minutes = Math.floor((totalSeconds % 3600) / 60);
  const seconds = totalSeconds % 60;
  const mm = String(minutes).padStart(2, "0");
  const ss = String(seconds).padStart(2, "0");
  return hours > 0 ? `${hours}:${mm}:${ss}` : `${mm}:${ss}`;
}

/** 距今多久 → "5m ago" / "2h ago" / "3d ago"（S3.1 离线卡 last seen；不足 1 分钟 "just now"）。 */
export function formatLastSeen(fromTs: number, nowTs: number = Date.now()): string {
  const minutes = Math.floor((nowTs - fromTs) / 60_000);
  if (minutes < 1) return "just now";
  if (minutes < 60) return `${minutes}m ago`;
  const hours = Math.floor(minutes / 60);
  if (hours < 24) return `${hours}h ago`;
  return `${Math.floor(hours / 24)}d ago`;
}

/**
 * 会话条目的相对时间（S2 侧栏 Session Item 右侧，复刻设计稿口径）：
 * 1 分钟内 "now"，1 小时内 "Nm"，24 小时内 "Nh"，昨天 "昨天"，更早 "周N"（周一..周日）。
 * 设计稿示例：now / 1h / 3h / 昨天 / 周一（S2.4 侧栏）。
 */
export function formatRelativeDay(iso: string, now: Date = new Date()): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) {
    return "";
  }
  const diffMs = now.getTime() - date.getTime();
  const minutes = Math.floor(diffMs / 60_000);
  if (minutes < 1) return "now";
  if (minutes < 60) return `${minutes}m`;
  // 日历意义上的「昨天」优先于小时数（昨天 20:00 到现在 06:00 是 10h，但标签仍应为「昨天」）
  const dayStart = (d: Date) => new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime();
  const dayDiff = Math.round((dayStart(now) - dayStart(date)) / 86_400_000);
  if (dayDiff === 1) return "Yesterday";
  const hours = Math.floor(minutes / 60);
  if (hours < 24) return `${hours}h`;
  const weekdays = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];
  return weekdays[date.getDay()];
}

/**
 * 会话条目里的 workdir 短名（2026-11-05 用户反馈：全路径太长，只显示
 * 最后一段目录名）。取路径最后一段："/Users/x/proj/conductor" →
 * "conductor"，"~/Projects/conductor" → "conductor"；根路径 "/" 原样返回；
 * 空串原样返回（草稿未选目录时元信息行不显示路径段）。全路径留在
 * SessionItem 的 title 悬停提示里，想看随时看得到。
 */
export function workdirName(path: string): string {
  if (path === "" || path === "/") {
    return path;
  }
  const trimmed = path.endsWith("/") ? path.slice(0, -1) : path;
  const idx = trimmed.lastIndexOf("/");
  return idx >= 0 ? trimmed.slice(idx + 1) : trimmed;
}

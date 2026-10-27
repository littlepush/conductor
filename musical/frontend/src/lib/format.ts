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

/** metadata generated_at → "2026-10-20 16:02"（取到分钟，T 换空格）。 */
export function formatGeneratedAt(iso: string): string {
  return iso.slice(0, 16).replace("T", " ");
}

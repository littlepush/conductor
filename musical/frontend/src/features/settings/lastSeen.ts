// 「上次在线」时刻的内存记录（S3.1 离线卡的 "offline · last seen 2h ago"）。
// 只有探活成功才更新；只做内存记录（设计没有为它定本地存储键位，刷新清零可接受——
// 离线多久本来就是模糊信息）。fixture 态不走这里，由 fixture 直接给固定文案。

const lastSeen = new Map<string, number>();

/** 探活成功时记录时刻（features/settings/hooks.ts 的 queryFn 调用）。 */
export function markServerSeen(serverId: string, ts: number = Date.now()): void {
  lastSeen.set(serverId, ts);
}

/** 读取上次在线时刻；从未成功过返回 null。 */
export function getLastSeen(serverId: string): number | null {
  return lastSeen.get(serverId) ?? null;
}

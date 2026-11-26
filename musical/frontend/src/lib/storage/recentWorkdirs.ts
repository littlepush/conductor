


import { readJson, unwrapItems, wrapItems, writeJson } from "./json";
import { RECENT_WORKDIRS_KEY } from "./keys";

export interface RecentWorkdir {
  serverId: string;
  workdir: string;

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


export const RECENT_WORKDIRS_LIMIT = 20;


export function loadRecentWorkdirs(): RecentWorkdir[] {
  return unwrapItems(readJson<unknown>(RECENT_WORKDIRS_KEY, null), isRecentWorkdir) ?? [];
}


function clamp(items: RecentWorkdir[]): RecentWorkdir[] {
  return items.slice(0, RECENT_WORKDIRS_LIMIT);
}


export function touchRecentWorkdir(entry: RecentWorkdir): RecentWorkdir[] {
  const rest = loadRecentWorkdirs().filter(
    (item) => !(item.serverId === entry.serverId && item.workdir === entry.workdir),
  );
  const next = clamp([entry, ...rest]);
  writeJson(RECENT_WORKDIRS_KEY, wrapItems(next));
  return next;
}


export function saveRecentWorkdirs(items: RecentWorkdir[]): void {
  writeJson(RECENT_WORKDIRS_KEY, wrapItems(clamp(items)));
}

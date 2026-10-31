// conductor.openedSessions 键位的读写（走查批 G3 侧栏数据源改版）：
// 侧栏只列「已打开的会话」，这份清单持久化在浏览器本地（刷新 / 重启不丢）。
// 存形如 {"version": 1, "items": [...]} 的外层结构（与 §3.3-③ 列表键位同口径）。
//
// 写入方：路由同步（app/sessionRouteSync.ts，打开会话的唯一入口）；
// 移除方：侧栏 ×（closeInstance，只移出已打开列表，服务端会话保留）与
// 服务器删除联动（该服务器全部条目移除）。S3.5 Storage 页 CLEAR ALL
// 连同其他 conductor.* 键一起清。

import { readJson, unwrapItems, wrapItems, writeJson } from "./json";
import { OPENED_SESSIONS_KEY } from "./keys";

/** 一条已打开会话的登记（元数据标题等仍以服务端查询为准，这里只存定位信息）。 */
export interface OpenedSession {
  serverId: string;
  sid: string;
  /** 打开时间（排序用：早打开的在列表上方，与定稿图 S2 侧栏 #1 在顶一致） */
  openedAt: string;
}

function isOpenedSession(value: unknown): value is OpenedSession {
  if (typeof value !== "object" || value === null) {
    return false;
  }
  const item = value as Partial<OpenedSession>;
  return typeof item.serverId === "string" && typeof item.sid === "string" && typeof item.openedAt === "string";
}

/** 读已打开会话清单：坏数据返回空数组。 */
export function loadOpenedSessions(): OpenedSession[] {
  const items = unwrapItems(readJson<unknown>(OPENED_SESSIONS_KEY, null), isOpenedSession) ?? [];
  return items;
}

/** 写已打开会话清单。 */
export function saveOpenedSessions(items: OpenedSession[]): void {
  writeJson(OPENED_SESSIONS_KEY, wrapItems(items));
}

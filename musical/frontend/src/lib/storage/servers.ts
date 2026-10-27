// conductor.servers / conductor.activeServer 两个键位的读写（方案 §3.3-③）。
// 服务器清单由 zustand store（stores/servers.ts）消费，这里只做纯读写与形态校验。

import type { AuthConfig, ServerEntry } from "../api/types";
import { readJson, unwrapItems, wrapItems, writeJson } from "./json";
import { ACTIVE_SERVER_KEY, SERVERS_KEY } from "./keys";

function isAuthConfig(value: unknown): value is AuthConfig {
  if (typeof value !== "object" || value === null) {
    return false;
  }
  const auth = value as { type?: unknown; token?: unknown; username?: unknown; password?: unknown };
  switch (auth.type) {
    case "none":
      return true;
    case "token":
      return typeof auth.token === "string";
    case "basic":
      return typeof auth.username === "string" && typeof auth.password === "string";
    default:
      return false;
  }
}

function isServerEntry(value: unknown): value is ServerEntry {
  if (typeof value !== "object" || value === null) {
    return false;
  }
  const entry = value as Partial<ServerEntry>;
  return (
    typeof entry.id === "string" &&
    typeof entry.name === "string" &&
    typeof entry.baseUrl === "string" &&
    isAuthConfig(entry.auth) &&
    typeof entry.createdAt === "string"
  );
}

/** 读服务器清单：坏数据（解析失败 / 版本不符 / 条目形态不符）返回空数组。 */
export function loadServers(): ServerEntry[] {
  return unwrapItems(readJson<unknown>(SERVERS_KEY, null), isServerEntry) ?? [];
}

/** 写服务器清单（带版本信封）。 */
export function saveServers(servers: ServerEntry[]): void {
  writeJson(SERVERS_KEY, wrapItems(servers));
}

/** 读当前服务器 id：不是字符串（含 null / 坏 JSON）返回 null。 */
export function loadActiveServerId(): string | null {
  const raw = readJson<unknown>(ACTIVE_SERVER_KEY, null);
  return typeof raw === "string" ? raw : null;
}

/** 写当前服务器 id。 */
export function saveActiveServerId(id: string): void {
  writeJson(ACTIVE_SERVER_KEY, id);
}

export { isServerEntry };

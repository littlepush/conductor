// 本地存储读写公共件：安全解析 JSON、校验存储信封形态（版本字段 + 坏数据容错）。
// 约定：列表类键位存 {"version": 1, "items": [...]} 信封；任何一步解析或校验
// 失败都返回调用方给的缺省值（不抛异常），下次写入时自然覆盖坏数据。

import { STORAGE_SCHEMA_VERSION } from "./keys";

/** 从 localStorage 安全读一个键：解析失败 / 形态不符返回 fallback。 */
export function readJson<T>(key: string, fallback: T): T {
  let raw: string | null = null;
  try {
    raw = localStorage.getItem(key);
  } catch {
    // 浏览器隐私模式等场景下 localStorage 可能不可用，按坏数据处理
    return fallback;
  }
  if (raw === null) {
    return fallback;
  }
  try {
    return JSON.parse(raw) as T;
  } catch {
    return fallback;
  }
}

/** 写 localStorage；不可用（隐私模式等）时静默失败，界面功能降级但不崩。 */
export function writeJson(key: string, value: unknown): void {
  try {
    localStorage.setItem(key, JSON.stringify(value));
  } catch {
    // 配额满 / 存储不可用：数据只留在内存，本次会话内仍可用
  }
}

interface VersionedEnvelope<T> {
  version: number;
  items: T[];
}

/** 校验并取出信封里的列表；版本不符 / 形态不符返回 null（坏数据容错）。 */
export function unwrapItems<T>(value: unknown, isItem: (item: unknown) => item is T): T[] | null {
  if (typeof value !== "object" || value === null) {
    return null;
  }
  const envelope = value as Partial<VersionedEnvelope<unknown>>;
  if (envelope.version !== STORAGE_SCHEMA_VERSION || !Array.isArray(envelope.items)) {
    return null;
  }
  // 容忍数组里的个别坏条目：跳过它们而不是整份丢弃
  const items: T[] = [];
  for (const item of envelope.items) {
    if (isItem(item)) {
      items.push(item);
    }
  }
  return items;
}

/** 包一层版本信封写入。 */
export function wrapItems<T>(items: T[]): VersionedEnvelope<T> {
  return { version: STORAGE_SCHEMA_VERSION, items };
}





import { STORAGE_SCHEMA_VERSION } from "./keys";


export function readJson<T>(key: string, fallback: T): T {
  let raw: string | null = null;
  try {
    raw = localStorage.getItem(key);
  } catch {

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


export function writeJson(key: string, value: unknown): void {
  try {
    localStorage.setItem(key, JSON.stringify(value));
  } catch {
    // Ignore expected cleanup failures.
  }
}

interface VersionedEnvelope<T> {
  version: number;
  items: T[];
}


export function unwrapItems<T>(value: unknown, isItem: (item: unknown) => item is T): T[] | null {
  if (typeof value !== "object" || value === null) {
    return null;
  }
  const envelope = value as Partial<VersionedEnvelope<unknown>>;
  if (envelope.version !== STORAGE_SCHEMA_VERSION || !Array.isArray(envelope.items)) {
    return null;
  }

  const items: T[] = [];
  for (const item of envelope.items) {
    if (isItem(item)) {
      items.push(item);
    }
  }
  return items;
}


export function wrapItems<T>(items: T[]): VersionedEnvelope<T> {
  return { version: STORAGE_SCHEMA_VERSION, items };
}

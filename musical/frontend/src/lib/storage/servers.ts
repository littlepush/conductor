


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


export function loadServers(): ServerEntry[] {
  return unwrapItems(readJson<unknown>(SERVERS_KEY, null), isServerEntry) ?? [];
}


export function saveServers(servers: ServerEntry[]): void {
  writeJson(SERVERS_KEY, wrapItems(servers));
}


export function loadActiveServerId(): string | null {
  const raw = readJson<unknown>(ACTIVE_SERVER_KEY, null);
  return typeof raw === "string" ? raw : null;
}


export function saveActiveServerId(id: string): void {
  writeJson(ACTIVE_SERVER_KEY, id);
}

export { isServerEntry };

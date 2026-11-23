// Conductor proxied-entry bootstrap (work item 288, design doc §8):
// when loaded from /p/{service_id}/web/, register "current origin +
// /p/{service_id}" as the active server (the same-origin session cookie is
// the credential, so auth stays NONE) and align the server name with the
// conductor service list. Local entries keep the existing behavior — no
// extra entry is added.
//
// Three pieces:
// 1. ensureProxyServer (before render, synchronous): put the entry in the
//    list and make it the active server;
// 2. refreshProxyServerName (after render, async): align the name from
//    GET /api/conductor/services; an expired session (401) jumps to
//    /login?next=… and returns to this page after signing in;
// 3. 401 fallback (registered after render): when any API answers 401 at
//    runtime, verify the site session against conductor first and only
//    redirect on a confirmed expiry — podium's own 401s must not be
//    misread as an expired conductor session.
//
// fetch/WebSocket URL building needs no change: REST and WS both build
// from the server entry's baseUrl (lib/api/request.ts, lib/ws/frames.ts),
// so the prefix rides along with baseUrl.

import { detectProxyEntry, proxyBaseUrl, proxyServerId } from "../lib/proxyEntry";
import { setUnauthorizedHandler } from "../lib/api/request";
import { loadServers, saveActiveServerId, saveServers } from "../lib/storage/servers";
import { useServersStore } from "../stores/servers";
import type { ProxyEntry } from "../lib/proxyEntry";

/** One conductor service-list item (§6 items[{id,name,…}]; only id/name are read). */
interface ConductorServiceItem {
  id?: unknown;
  name?: unknown;
}

/** Placeholder name until the conductor list aligns it. */
const PLACEHOLDER_NAME = "REMOTE";

/**
 * Pre-render bootstrap: when the entry already exists, correct its baseUrl
 * and pin auth to NONE; otherwise register it. Whatever else the list
 * holds, a proxied load makes this entry the active server (design doc §8:
 * the proxied entry's default service address is origin + /p/{id}).
 */
export function ensureProxyServer(origin: string, entry: ProxyEntry): void {
  const serverId = proxyServerId(entry.serviceId);
  const baseUrl = proxyBaseUrl(origin, entry.serviceId);
  const servers = loadServers();
  const index = servers.findIndex((server) => server.id === serverId);
  if (index >= 0) {
    // Existing entry for this service: correct the address, pin auth to NONE
    // (the credential is the same-origin cookie).
    servers[index] = { ...servers[index], baseUrl, auth: { type: "none" } };
  } else {
    servers.push({
      id: serverId,
      name: PLACEHOLDER_NAME,
      baseUrl,
      auth: { type: "none" },
      createdAt: new Date().toISOString(),
    });
  }
  saveServers(servers);
  saveActiveServerId(serverId);
  // Same pattern as initServers: storage first, then the store state
  // (pre-render, so no zustand actions are involved).
  useServersStore.setState({ servers, activeServerId: serverId });
}

/** Expired session: jump to /login and come back afterwards (design doc §8).
 *  The hash rides along so a #/session/… route survives the round trip.
 *  Re-entry guarded — the redirect fires at most once. */
let redirectingToLogin = false;

export function redirectToLoginForExpiredSession(): void {
  if (redirectingToLogin) return;
  redirectingToLogin = true;
  const current = window.location.pathname + window.location.search + window.location.hash;
  window.location.assign(`/login?next=${encodeURIComponent(current)}`);
}

/**
 * Verify the site session against conductor; redirect only on a confirmed
 * expiry. When conductor is unreachable the page stays — a network failure
 * must not turn into a login-page loop.
 */
async function verifySessionThenRedirect(): Promise<void> {
  try {
    const response = await fetch("/api/conductor/me", { headers: { Accept: "application/json" } });
    if (response.status === 401) {
      redirectToLoginForExpiredSession();
    }
  } catch {
    // conductor unreachable: stay on the page.
  }
}

/**
 * Post-render bootstrap: register the 401 fallback and align the server
 * name. Called only on a proxied load.
 */
export function startProxyEntrySession(entry: ProxyEntry): void {
  const serverId = proxyServerId(entry.serviceId);
  // Runtime 401s verify the session before any redirect (local entries do
  // not register a handler, so their behavior is unchanged).
  setUnauthorizedHandler(() => {
    void verifySessionThenRedirect();
  });
  void refreshProxyServerName(serverId, entry.serviceId);
}

/** GET /api/conductor/services and write the service name into the entry. */
export async function refreshProxyServerName(serverId: string, serviceId: string): Promise<void> {
  let items: ConductorServiceItem[];
  try {
    const response = await fetch("/api/conductor/services", {
      headers: { Accept: "application/json" },
    });
    if (response.status === 401) {
      redirectToLoginForExpiredSession();
      return;
    }
    if (!response.ok) {
      return; // a failed name alignment must not block the console; the placeholder stays
    }
    const body = (await response.json()) as { items?: ConductorServiceItem[] };
    items = Array.isArray(body.items) ? body.items : [];
  } catch {
    return; // network failure, same treatment
  }
  const match = items.find((item) => item.id === serviceId);
  const name = typeof match?.name === "string" && match.name ? match.name : null;
  if (!name) return;
  const store = useServersStore.getState();
  if (store.servers.some((server) => server.id === serverId)) {
    store.updateServer(serverId, { name });
  }
}

/** Bootstrap entry point (called from main.tsx): detect the proxied entry and
 *  run the pre-render step; a local load is a no-op. */
export function applyProxyEntryBootstrap(): ProxyEntry | null {
  const entry = detectProxyEntry(window.location.pathname);
  if (!entry) {
    return null;
  }
  ensureProxyServer(window.location.origin, entry);
  return entry;
}

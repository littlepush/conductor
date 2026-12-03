// Conductor proxied-entry bootstrap (work item 288, design doc §8):
// when loaded from /p/{service_id}/web/, detect the service prefix and
// register the runtime 401 handler. Server initialization uses the prefix
// directly and does not register the proxy or query the Site service list.
// When any API answers 401 at runtime, verify the Site session first and
// redirect only on a confirmed expiry. Podium's own 401 responses must not
// be misread as an expired Site session.
//
// fetch/WebSocket URL building needs no change: REST and WS both build
// from the server entry's baseUrl (lib/api/request.ts, lib/ws/frames.ts),
// so the prefix rides along with baseUrl.

import { detectProxyEntry } from "../lib/proxyEntry";
import { setUnauthorizedHandler } from "../lib/api/request";
import type { ProxyEntry } from "../lib/proxyEntry";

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
 * Post-render bootstrap: register the 401 fallback for a Site entry.
 */
export function startProxyEntrySession(): void {
  // Runtime 401s verify the session before any redirect (local entries do
  // not register a handler, so their behavior is unchanged).
  setUnauthorizedHandler(() => {
    void verifySessionThenRedirect();
  });
}

/** Bootstrap entry point (called from main.tsx): detect the Site entry. */
export function applyProxyEntryBootstrap(): ProxyEntry | null {
  return detectProxyEntry(window.location.pathname);
}

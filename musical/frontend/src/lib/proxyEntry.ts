// Conductor proxied-entry detection (work item 288, design doc §8):
// one build is served by podium at /web/ and proxied by conductor under
// /p/{service_id}/web/. This module does one thing: read the page URL path
// and report whether we are under a proxied prefix, plus the service id.
// Pure functions, no global state; consumed by the main.tsx bootstrap and
// by tests.
//
// Path shapes (conductor routes, design doc §4): /p/{service_id},
// /p/{service_id}/web, /p/{service_id}/web/{tail}; pages only load through
// the last two. The service id is a conductor-generated UUID (lowercase
// 8-4-4-4-12 hex), and the check enforces that shape so a path that merely
// looks like /p/xxx/web is never mistaken for a proxied entry.

/** Proxied-entry facts: the service id comes from the URL; callers build the rest. */
export interface ProxyEntry {
  readonly serviceId: string;
}

/** UUID shape (8-4-4-4-12 hex, case-insensitive). */
const SERVICE_ID_PATTERN = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

/** Page path shapes: /p/{service_id}/web or /p/{service_id}/web/…. */
const PROXY_PATH_PATTERN = /^\/p\/([^/]+)\/web(?:\/.*)?$/;

/**
 * Detect the proxied entry: when the path sits under some service's
 * /p/{id}/web/ prefix, return its service id; local entries (/web/, /, …)
 * and any non-matching shape return null.
 */
export function detectProxyEntry(pathname: string): ProxyEntry | null {
  const match = PROXY_PATH_PATTERN.exec(pathname);
  if (!match) {
    return null;
  }
  const serviceId = match[1];
  return SERVICE_ID_PATTERN.test(serviceId) ? { serviceId } : null;
}

/** Stable server-entry id prefix for a proxied service: srv_p_ + service_id. */
export function proxyServerId(serviceId: string): string {
  return `srv_p_${serviceId}`;
}

/** The proxied server's baseUrl: current origin + /p/{service_id} (design doc §8). */
export function proxyBaseUrl(origin: string, serviceId: string): string {
  return `${origin}/p/${serviceId}`;
}

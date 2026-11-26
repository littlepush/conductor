// Vitest for the proxied-entry detection: path shapes, service id check,
// entry id and baseUrl assembly.

import { describe, expect, it } from "vitest";

import { detectProxyEntry, proxyBaseUrl, proxyServerId } from "./proxyEntry";

const SERVICE_ID = "0f4c9b2e-8a31-4d6f-9a52-1b7c3e5d4a10";

describe("documented behavior", () => {
  it("detects /p/{id}/web/ and /p/{id}/web", () => {
    expect(detectProxyEntry(`/p/${SERVICE_ID}/web/`)).toEqual({ serviceId: SERVICE_ID });
    expect(detectProxyEntry(`/p/${SERVICE_ID}/web`)).toEqual({ serviceId: SERVICE_ID });
    expect(detectProxyEntry(`/p/${SERVICE_ID}/web/assets/x.js`)).toEqual({
      serviceId: SERVICE_ID,
    });
  });

  it("rejects non-UUID service ids", () => {
    expect(detectProxyEntry("/p/hello/web/")).toBeNull();
    expect(detectProxyEntry("/p/0f4c9b2e-8a31-4d6f-9a52/web/")).toBeNull();
  });

  it("returns null for local entry paths", () => {
    expect(detectProxyEntry("/")).toBeNull();
    expect(detectProxyEntry("/web/")).toBeNull();
    expect(detectProxyEntry("/p/")).toBeNull();
    expect(detectProxyEntry(`/p/${SERVICE_ID}/`)).toBeNull();
    expect(detectProxyEntry(`/p/${SERVICE_ID}/api/sessions`)).toBeNull();
  });

  it("accepts UUIDs case-insensitively", () => {
    expect(detectProxyEntry(`/p/${SERVICE_ID.toUpperCase()}/web/`)).toEqual({
      serviceId: SERVICE_ID.toUpperCase(),
    });
  });
});

describe("proxyServerId / proxyBaseUrl", () => {
  it("entry id is stable and carries the service id", () => {
    expect(proxyServerId(SERVICE_ID)).toBe(`srv_p_${SERVICE_ID}`);
  });

  it("baseUrl = origin + /p/{service_id}", () => {
    expect(proxyBaseUrl("http://127.0.0.1:8420", SERVICE_ID)).toBe(
      `http://127.0.0.1:8420/p/${SERVICE_ID}`,
    );
  });
});

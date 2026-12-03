// Vitest for the proxied-entry detection: path shapes, service id check,
// and baseUrl assembly.

import { describe, expect, it } from "vitest";

import { detectProxyEntry, proxyBaseUrl } from "./proxyEntry";

const SERVICE_ID = "0f4c9b2e-8a31-4d6f-9a52-1b7c3e5d4a10";

describe("detectProxyEntry", () => {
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

describe("proxyBaseUrl", () => {
  it("baseUrl = origin + /p/{service_id}", () => {
    expect(proxyBaseUrl("http://127.0.0.1:8420", SERVICE_ID)).toBe(
      `http://127.0.0.1:8420/p/${SERVICE_ID}`,
    );
  });
});

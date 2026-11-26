// Webroot settings API (GET / PUT /api/settings/webroot, work item #271):
// GET returns the current directory and the startup directory; PUT sends the
// new directory as JSON and a 400 keeps the current value on the server.

import { afterEach, describe, expect, it, vi } from "vitest";

import { ApiError } from "./request";
import type { ServerEntry } from "./types";
import { getWebroot, putWebroot } from "./webroot";

const SERVER: ServerEntry = {
  id: "srv_local",
  name: "LOCAL",
  baseUrl: "http://127.0.0.1:4099",
  auth: { type: "none" },
  createdAt: "2026-11-20T00:00:00.000Z",
};

function stubRaw(status: number, body: string, headers: Record<string, string> = {}): void {
  vi.stubGlobal(
    "fetch",
    vi.fn().mockResolvedValue(new Response(body, { status, headers })),
  );
}

function lastFetchCall(): [string, RequestInit] {
  const calls = vi.mocked(fetch).mock.calls;
  const [url, init] = calls[calls.length - 1];
  return [String(url), init as RequestInit];
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("documented behavior", () => {
  it("returns the current directory and the startup directory", async () => {
    stubRaw(
      200,
      JSON.stringify({ path: "/srv/musical/build-b", startup_path: "/srv/musical/build-a" }),
    );
    const result = await getWebroot(SERVER);
    expect(result).toEqual({
      path: "/srv/musical/build-b",
      startup_path: "/srv/musical/build-a",
    });
    const [url, init] = lastFetchCall();
    expect(url).toBe("http://127.0.0.1:4099/api/settings/webroot");
    expect(init.method ?? "GET").toBe("GET");
  });

  it("a 400 error body parses into an ApiError with code and message", async () => {
    stubRaw(
      400,
      JSON.stringify({
        error: { code: "bad_request", message: "path is not an existing directory: /tmp/nope" },
      }),
    );
    const error = await getWebroot(SERVER).catch((e: unknown) => e);
    expect(error).toBeInstanceOf(ApiError);
    expect((error as ApiError).code).toBe("bad_request");
    expect((error as ApiError).message).toBe("path is not an existing directory: /tmp/nope");
  });
});

describe("documented behavior", () => {
  it("sends the directory as the JSON body and returns the updated values", async () => {
    stubRaw(
      200,
      JSON.stringify({ path: "/srv/musical/build-b", startup_path: "/srv/musical/build-a" }),
    );
    const result = await putWebroot(SERVER, "/srv/musical/build-b");
    expect(result.path).toBe("/srv/musical/build-b");
    expect(result.startup_path).toBe("/srv/musical/build-a");
    const [url, init] = lastFetchCall();
    expect(url).toBe("http://127.0.0.1:4099/api/settings/webroot");
    expect(init.method).toBe("PUT");
    expect(init.body).toBe(JSON.stringify({ path: "/srv/musical/build-b" }));
  });

  it("a rejected PUT keeps throwing an ApiError the page can show", async () => {
    stubRaw(
      400,
      JSON.stringify({
        error: { code: "bad_request", message: "path is not an existing directory: /tmp/nope" },
      }),
    );
    const error = await putWebroot(SERVER, "/tmp/nope").catch((e: unknown) => e);
    expect(error).toBeInstanceOf(ApiError);
    expect((error as ApiError).status).toBe(400);
    expect((error as ApiError).code).toBe("bad_request");
  });
});

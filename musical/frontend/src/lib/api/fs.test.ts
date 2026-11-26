


import { afterEach, describe, expect, it, vi } from "vitest";

import { listFs, listWorkdirFs, readWorkdirFsContent } from "./fs";
import type { ServerEntry } from "./types";

const SERVER: ServerEntry = {
  id: "srv_f",
  name: "F",
  baseUrl: "http://127.0.0.1:4099",
  auth: { type: "none" },
  createdAt: "2026-10-28T00:00:00.000Z",
};

function stubFetch(): ReturnType<typeof vi.fn> {
  const fetchMock = vi.fn().mockImplementation(
    () =>
      Promise.resolve(
        new Response(JSON.stringify({ path: "", parent: null, entries: [], truncated: false }), {
          status: 200,
        }),
      ),
  );
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("listFs / listWorkdirFs URL", () => {
  it("session level:path path", async () => {
    const fetchMock = stubFetch();
    await listFs(SERVER, "cs_1");
    await listFs(SERVER, "cs_1", "src/util dir");
    expect(fetchMock.mock.calls[0][0]).toBe("http://127.0.0.1:4099/api/sessions/cs_1/fs");
    expect(fetchMock.mock.calls[1][0]).toBe(
      "http://127.0.0.1:4099/api/sessions/cs_1/fs?path=src%2Futil%20dir",
    );
  });

  it("sends the workdir and relative path for a workdir-scoped request", async () => {
    const fetchMock = stubFetch();
    await listWorkdirFs(SERVER, "~/projects/conductor");
    await listWorkdirFs(SERVER, "~/projects/conductor", "src?a");
    expect(fetchMock.mock.calls[0][0]).toBe(
      "http://127.0.0.1:4099/api/fs/browse?workdir=%7E%2Fprojects%2Fconductor",
    );
    expect(fetchMock.mock.calls[1][0]).toBe(
      "http://127.0.0.1:4099/api/fs/browse?workdir=%7E%2Fprojects%2Fconductor&path=src%3Fa",
    );
  });

  it("workdir content:workdir and path", async () => {
    const fetchMock = stubFetch();
    await readWorkdirFsContent(SERVER, "~/w", "README.md");
    expect(fetchMock.mock.calls[0][0]).toBe(
      "http://127.0.0.1:4099/api/fs/content?workdir=%7E%2Fw&path=README.md",
    );
  });
});

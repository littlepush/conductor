// fs 接口 vitest：会话级与 workdir 级（api.md §13.6，GitLab Issue #46）都拼对
// URL 与参数；错误分支抛 ApiError。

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

describe("listFs / listWorkdirFs URL 拼接", () => {
  it("会话级：path 编码进查询串，缺省不带 path 参数", async () => {
    const fetchMock = stubFetch();
    await listFs(SERVER, "cs_1");
    await listFs(SERVER, "cs_1", "src/util dir");
    expect(fetchMock.mock.calls[0][0]).toBe("http://127.0.0.1:4099/api/sessions/cs_1/fs");
    expect(fetchMock.mock.calls[1][0]).toBe(
      "http://127.0.0.1:4099/api/sessions/cs_1/fs?path=src%2Futil%20dir",
    );
  });

  it("workdir 级（§13.6）：workdir 必带，path 缺省不带", async () => {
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

  it("workdir 级读内容：workdir 与 path 都必带", async () => {
    const fetchMock = stubFetch();
    await readWorkdirFsContent(SERVER, "~/w", "README.md");
    expect(fetchMock.mock.calls[0][0]).toBe(
      "http://127.0.0.1:4099/api/fs/content?workdir=%7E%2Fw&path=README.md",
    );
  });
});

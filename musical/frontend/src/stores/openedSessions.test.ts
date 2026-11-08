// 已打开会话清单 store 测试（清单跟服务端走，api.md §4.6）：
// - 首次登记插到表头（最新打开在最上，openedAt 倒序）；
// - 切换已登记的会话（重复 register）保持原位与原时间、不再调服务端；
// - × 移除后重新打开 = 重新登记，插到表头；
// - removeServer 只清本地该服务器条目，不调服务端；
// - refreshOpenedSessions 以服务端成功响应重建清单（整体倒序；拉取失败的
//   服务器不出条目）；
// - 启动竞态收敛：全量刷新先于登记响应返回把条目重建掉，登记成功后补回。

import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { listOpenedSessions, registerOpenedSession, removeOpenedSession } from "../lib/api/openedSessions";
import type { OpenedSessionEntry } from "../lib/api/openedSessions";
import type { ServerEntry } from "../lib/api/types";
import { refreshOpenedSessions, refreshOpenedSessionsFor, useOpenedSessionsStore } from "./openedSessions";
import { useServersStore } from "./servers";

vi.mock("../lib/api/openedSessions");

const SERVER_A: ServerEntry = {
  id: "srv_a",
  name: "A",
  baseUrl: "http://a.local",
  auth: { type: "none" },
  createdAt: "2026-11-04T00:00:00.000Z",
};
const SERVER_B: ServerEntry = {
  id: "srv_b",
  name: "B",
  baseUrl: "http://b.local",
  auth: { type: "none" },
  createdAt: "2026-11-04T00:00:00.000Z",
};

function items() {
  return useOpenedSessionsStore.getState().items;
}

/** 固定系统时钟（登记时间确定，倒序断言稳定）。 */
function tick(iso: string) {
  vi.setSystemTime(new Date(iso));
}

beforeEach(() => {
  vi.useFakeTimers();
  vi.setSystemTime(new Date("2026-11-04T10:00:00.000Z"));
  vi.clearAllMocks();
  useServersStore.setState({ servers: [SERVER_A, SERVER_B], activeServerId: SERVER_A.id });
  useOpenedSessionsStore.setState({ items: [] });
});

afterEach(() => {
  vi.useRealTimers();
});

describe("openedSessions 清单顺序与服务端同步", () => {
  it("首次登记插到表头（最新打开在最上），并向对应服务器发登记请求", async () => {
    vi.mocked(registerOpenedSession).mockResolvedValue({ session_id: "cs_1", opened_at: "" });
    tick("2026-11-04T10:00:01.000Z");
    useOpenedSessionsStore.getState().register("srv_a", "cs_1");
    tick("2026-11-04T10:00:02.000Z");
    useOpenedSessionsStore.getState().register("srv_a", "cs_2");
    tick("2026-11-04T10:00:03.000Z");
    useOpenedSessionsStore.getState().register("srv_b", "cs_3");
    expect(items().map((item) => `${item.serverId}/${item.sid}`)).toEqual([
      "srv_b/cs_3",
      "srv_a/cs_2",
      "srv_a/cs_1",
    ]);
    await vi.waitFor(() => expect(vi.mocked(registerOpenedSession).mock.calls.length).toBe(3));
    expect(vi.mocked(registerOpenedSession).mock.calls[0]).toEqual([SERVER_A, "cs_1"]);
    expect(vi.mocked(registerOpenedSession).mock.calls[2]).toEqual([SERVER_B, "cs_3"]);
  });

  it("切换已登记的会话（重复 register）保持原位与原时间，且不再调服务端", async () => {
    vi.mocked(registerOpenedSession).mockResolvedValue({ session_id: "", opened_at: "" });
    tick("2026-11-04T10:00:01.000Z");
    useOpenedSessionsStore.getState().register("srv_a", "cs_1");
    tick("2026-11-04T10:00:02.000Z");
    useOpenedSessionsStore.getState().register("srv_a", "cs_2");
    tick("2026-11-04T10:00:03.000Z");
    useOpenedSessionsStore.getState().register("srv_a", "cs_3");
    await vi.waitFor(() => expect(vi.mocked(registerOpenedSession).mock.calls.length).toBe(3));
    const before = items();
    // 用户点侧栏中间一条：路由同步再次登记 cs_2
    useOpenedSessionsStore.getState().register("srv_a", "cs_2");
    expect(items()).toEqual(before);
    expect(vi.mocked(registerOpenedSession).mock.calls.length).toBe(3);
  });

  it("× 移除后重新打开 = 重新登记，插到表头", async () => {
    vi.mocked(registerOpenedSession).mockResolvedValue({ session_id: "", opened_at: "" });
    vi.mocked(removeOpenedSession).mockResolvedValue(null);
    tick("2026-11-04T10:00:01.000Z");
    useOpenedSessionsStore.getState().register("srv_a", "cs_1");
    tick("2026-11-04T10:00:02.000Z");
    useOpenedSessionsStore.getState().register("srv_a", "cs_2");
    useOpenedSessionsStore.getState().remove("srv_a", "cs_1");
    expect(items().map((item) => item.sid)).toEqual(["cs_2"]);
    await vi.waitFor(() => expect(vi.mocked(removeOpenedSession)).toHaveBeenCalledWith(SERVER_A, "cs_1"));
    tick("2026-11-04T10:00:03.000Z");
    useOpenedSessionsStore.getState().register("srv_a", "cs_1");
    expect(items().map((item) => item.sid)).toEqual(["cs_1", "cs_2"]);
  });

  it("removeServer 清掉该服务器全部条目（含未挂载的登记），不调服务端", async () => {
    vi.mocked(registerOpenedSession).mockResolvedValue({ session_id: "", opened_at: "" });
    useOpenedSessionsStore.getState().register("srv_a", "cs_1");
    useOpenedSessionsStore.getState().register("srv_b", "cs_2");
    useOpenedSessionsStore.getState().removeServer("srv_a");
    expect(items().map((item) => `${item.serverId}/${item.sid}`)).toEqual(["srv_b/cs_2"]);
    expect(vi.mocked(removeOpenedSession)).not.toHaveBeenCalled();
  });

  it("清单里没有的服务器 id：本地照常登记，不发服务端请求", async () => {
    useOpenedSessionsStore.getState().register("srv_gone", "cs_9");
    expect(items().map((item) => item.sid)).toEqual(["cs_9"]);
    expect(vi.mocked(registerOpenedSession)).not.toHaveBeenCalled();
  });
});

describe("refreshOpenedSessions（启动全量拉取）", () => {
  it("以成功响应重建清单：服务器 id 换成本地 id，整体按 openedAt 倒序", async () => {
    vi.mocked(listOpenedSessions).mockImplementation(async (server) => {
      if (server.id === "srv_a") {
        return {
          items: [
            { session_id: "cs_1", opened_at: "2026-11-04T09:00:00.000Z" },
            { session_id: "cs_2", opened_at: "2026-11-04T11:00:00.000Z" },
          ],
          total: 2,
        };
      }
      return { items: [{ session_id: "cs_3", opened_at: "2026-11-04T10:00:00.000Z" }], total: 1 };
    });
    await refreshOpenedSessions();
    expect(items().map((item) => `${item.serverId}/${item.sid}`)).toEqual([
      "srv_a/cs_2",
      "srv_b/cs_3",
      "srv_a/cs_1",
    ]);
  });

  it("拉取失败的服务器不出条目，其他服务器照常", async () => {
    vi.mocked(listOpenedSessions).mockImplementation(async (server) => {
      if (server.id === "srv_a") {
        throw new Error("offline");
      }
      return { items: [{ session_id: "cs_3", opened_at: "2026-11-04T10:00:00.000Z" }], total: 1 };
    });
    await refreshOpenedSessions();
    expect(items().map((item) => `${item.serverId}/${item.sid}`)).toEqual(["srv_b/cs_3"]);
  });

  it("启动竞态：全量刷新先于登记响应返回，登记成功后补回条目", async () => {
    let resolvePost: ((entry: OpenedSessionEntry) => void) | undefined;
    vi.mocked(registerOpenedSession).mockReturnValue(
      new Promise<OpenedSessionEntry>((resolve) => {
        resolvePost = resolve;
      }),
    );
    vi.mocked(listOpenedSessions).mockResolvedValue({ items: [], total: 0 });

    tick("2026-11-04T10:00:01.000Z");
    useOpenedSessionsStore.getState().register("srv_a", "cs_1");
    // 本地乐观插入（界面即时反馈）
    expect(items().map((item) => item.sid)).toEqual(["cs_1"]);
    // 全量刷新先于登记响应返回：重建把条目丢掉
    await refreshOpenedSessions();
    expect(items()).toEqual([]);
    // 登记响应到达：补回条目
    resolvePost?.({ session_id: "cs_1", opened_at: "2026-11-04T10:00:01.000Z" });
    await Promise.resolve();
    await Promise.resolve();
    expect(items().map((item) => item.sid)).toEqual(["cs_1"]);
  });
});

describe("dropLocal 与按服务器刷新（2026-11-08 多端实时同步）", () => {
  it("dropLocal 只移除本地条目，不调服务端 API（区别于 remove）", () => {
    useOpenedSessionsStore.setState({
      items: [
        { serverId: "srv_a", sid: "cs_1", openedAt: "2026-11-04T10:00:01.000Z" },
        { serverId: "srv_b", sid: "cs_2", openedAt: "2026-11-04T10:00:02.000Z" },
      ],
    });
    useOpenedSessionsStore.getState().dropLocal("srv_a", "cs_1");
    expect(items()).toEqual([{ serverId: "srv_b", sid: "cs_2", openedAt: "2026-11-04T10:00:02.000Z" }]);
    // 未登记条目的 dropLocal 是安全空操作
    useOpenedSessionsStore.getState().dropLocal("srv_a", "cs_404");
    expect(items()).toHaveLength(1);
    expect(vi.mocked(removeOpenedSession)).not.toHaveBeenCalled();
  });

  it("refreshOpenedSessionsFor 只重建该服务器的条目，其他服务器条目保持", async () => {
    vi.mocked(listOpenedSessions).mockResolvedValue({
      items: [{ session_id: "cs_9", opened_at: "2026-11-04T11:00:00.000Z" }],
      total: 1,
    });
    useOpenedSessionsStore.setState({
      items: [
        { serverId: "srv_a", sid: "cs_old_a", openedAt: "2026-11-04T09:00:00.000Z" },
        { serverId: "srv_b", sid: "cs_keep", openedAt: "2026-11-04T10:00:00.000Z" },
      ],
    });
    await refreshOpenedSessionsFor("srv_a");
    // srv_a 被服务端响应重建（cs_old_a 消失、cs_9 进入）；srv_b 原样保留；
    // 整体仍按 openedAt 倒序（11:00 在 10:00 之前）
    expect(items()).toEqual([
      { serverId: "srv_a", sid: "cs_9", openedAt: "2026-11-04T11:00:00.000Z" },
      { serverId: "srv_b", sid: "cs_keep", openedAt: "2026-11-04T10:00:00.000Z" },
    ]);
    expect(vi.mocked(listOpenedSessions)).toHaveBeenCalledWith(SERVER_A);
  });

  it("refreshOpenedSessionsFor 拉取失败保持现状", async () => {
    vi.mocked(listOpenedSessions).mockRejectedValue(new Error("offline"));
    const before = items();
    await refreshOpenedSessionsFor("srv_a");
    expect(items()).toEqual(before);
  });

  it("refreshOpenedSessionsFor 服务器已从清单删除时清掉其全部条目", async () => {
    useOpenedSessionsStore.setState({
      items: [{ serverId: "srv_ghost", sid: "cs_g", openedAt: "2026-11-04T10:00:00.000Z" }],
    });
    await refreshOpenedSessionsFor("srv_ghost");
    expect(items()).toEqual([]);
  });
});

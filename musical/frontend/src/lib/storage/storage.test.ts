// 本地存储的 vitest：键位读写、版本信封、坏数据容错（坏 JSON / 版本不符 /
// 条目形态不符 / 数组内个别坏条目）、recentWorkdirs 上限 20 条。

import { beforeEach, describe, expect, it } from "vitest";

import { readJson, unwrapItems, wrapItems } from "./json";
import { ACTIVE_SERVER_KEY, RECENT_WORKDIRS_KEY, SERVERS_KEY } from "./keys";
import {
  RECENT_WORKDIRS_LIMIT,
  loadRecentWorkdirs,
  saveRecentWorkdirs,
  touchRecentWorkdir,
} from "./recentWorkdirs";
import { loadActiveServerId, loadServers, saveActiveServerId, saveServers } from "./servers";
import type { ServerEntry } from "../api/types";

function makeServer(id: string): ServerEntry {
  return { id, name: id, baseUrl: "http://h:1", auth: { type: "none" }, createdAt: "2026-10-28T00:00:00.000Z" };
}

beforeEach(() => {
  localStorage.clear();
});

describe("readJson / wrapItems", () => {
  it("键不存在返回 fallback", () => {
    expect(readJson("nope", 42)).toBe(42);
  });

  it("坏 JSON 返回 fallback（不抛异常）", () => {
    localStorage.setItem("k", "{not json");
    expect(readJson("k", "fb")).toBe("fb");
  });

  it("版本不符的信封按坏数据处理", () => {
    const items = unwrapItems({ version: 999, items: [] }, (v): v is string => typeof v === "string");
    expect(items).toBeNull();
  });

  it("数组内个别坏条目被跳过，好条目保留", () => {
    const items = unwrapItems(wrapItems(["a", 1, "b"]), (v): v is string => typeof v === "string");
    expect(items).toEqual(["a", "b"]);
  });
});

describe("servers 键位", () => {
  it("读写往返", () => {
    const servers = [makeServer("srv_a"), makeServer("srv_b")];
    saveServers(servers);
    expect(loadServers()).toEqual(servers);
    expect(localStorage.getItem(SERVERS_KEY)).toContain('"version":1');
  });

  it("坏 JSON 返回空数组", () => {
    localStorage.setItem(SERVERS_KEY, "garbage");
    expect(loadServers()).toEqual([]);
  });

  it("版本不符返回空数组", () => {
    localStorage.setItem(SERVERS_KEY, JSON.stringify({ version: 2, items: [makeServer("srv_a")] }));
    expect(loadServers()).toEqual([]);
  });

  it("条目缺字段被跳过（坏数据容错）", () => {
    const good = makeServer("srv_a");
    localStorage.setItem(
      SERVERS_KEY,
      JSON.stringify({ version: 1, items: [good, { id: "broken" }, { ...good, id: "srv_b", auth: { type: "mystery" } }] }),
    );
    expect(loadServers()).toEqual([good]);
  });

  it("activeServer 读写与坏数据容错", () => {
    expect(loadActiveServerId()).toBeNull();
    localStorage.setItem(ACTIVE_SERVER_KEY, "not json at all");
    expect(loadActiveServerId()).toBeNull();
    saveActiveServerId("srv_a");
    expect(loadActiveServerId()).toBe("srv_a");
  });
});

describe("recentWorkdirs 键位", () => {
  it("登记使用：同服务器同路径去重置顶", () => {
    touchRecentWorkdir({ serverId: "s1", workdir: "/a", usedAt: "2026-10-01T00:00:00.000Z" });
    touchRecentWorkdir({ serverId: "s1", workdir: "/b", usedAt: "2026-10-02T00:00:00.000Z" });
    const list = touchRecentWorkdir({ serverId: "s1", workdir: "/a", usedAt: "2026-10-03T00:00:00.000Z" });
    expect(list.map((item) => item.workdir)).toEqual(["/a", "/b"]);
  });

  it("超出 20 条截断（§3.3-③ 上限）", () => {
    for (let index = 0; index < RECENT_WORKDIRS_LIMIT + 5; index += 1) {
      touchRecentWorkdir({ serverId: "s1", workdir: `/w${index}`, usedAt: `2026-10-01T00:00:0${index % 10}.000Z` });
    }
    const list = loadRecentWorkdirs();
    expect(list.length).toBe(RECENT_WORKDIRS_LIMIT);
    expect(list[0].workdir).toBe(`/w${RECENT_WORKDIRS_LIMIT + 4}`);
  });

  it("坏数据返回空数组", () => {
    localStorage.setItem(RECENT_WORKDIRS_KEY, "[1,2,3]");
    expect(loadRecentWorkdirs()).toEqual([]);
  });

  it("整体写入也裁剪到上限", () => {
    const items = Array.from({ length: 30 }, (_, index) => ({
      serverId: "s1",
      workdir: `/w${index}`,
      usedAt: "2026-10-01T00:00:00.000Z",
    }));
    saveRecentWorkdirs(items);
    expect(loadRecentWorkdirs().length).toBe(RECENT_WORKDIRS_LIMIT);
  });
});

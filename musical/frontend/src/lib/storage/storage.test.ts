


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
  it("key missing return fallback", () => {
    expect(readJson("nope", 42)).toBe(42);
  });

  it("invalid JSON return fallback()", () => {
    localStorage.setItem("k", "{not json");
    expect(readJson("k", "fb")).toBe("fb");
  });

  it("treats an unsupported envelope version as invalid data", () => {
    const items = unwrapItems({ version: 999, items: [] }, (v): v is string => typeof v === "string");
    expect(items).toBeNull();
  });

  it("skips invalid entries while keeping valid entries", () => {
    const items = unwrapItems(wrapItems(["a", 1, "b"]), (v): v is string => typeof v === "string");
    expect(items).toEqual(["a", "b"]);
  });
});

describe("server storage", () => {
  it("round-trips server entries", () => {
    const servers = [makeServer("srv_a"), makeServer("srv_b")];
    saveServers(servers);
    expect(loadServers()).toEqual(servers);
    expect(localStorage.getItem(SERVERS_KEY)).toContain('"version":1');
  });

  it("invalid JSON return empty array", () => {
    localStorage.setItem(SERVERS_KEY, "garbage");
    expect(loadServers()).toEqual([]);
  });

  it("return empty array", () => {
    localStorage.setItem(SERVERS_KEY, JSON.stringify({ version: 2, items: [makeServer("srv_a")] }));
    expect(loadServers()).toEqual([]);
  });

  it("skips server entries with missing fields", () => {
    const good = makeServer("srv_a");
    localStorage.setItem(
      SERVERS_KEY,
      JSON.stringify({ version: 1, items: [good, { id: "broken" }, { ...good, id: "srv_b", auth: { type: "mystery" } }] }),
    );
    expect(loadServers()).toEqual([good]);
  });

  it("activeServer and", () => {
    expect(loadActiveServerId()).toBeNull();
    localStorage.setItem(ACTIVE_SERVER_KEY, "not json at all");
    expect(loadActiveServerId()).toBeNull();
    saveActiveServerId("srv_a");
    expect(loadActiveServerId()).toBe("srv_a");
  });
});

describe("recent workdir storage", () => {
  it("same server same path", () => {
    touchRecentWorkdir({ serverId: "s1", workdir: "/a", usedAt: "2026-10-01T00:00:00.000Z" });
    touchRecentWorkdir({ serverId: "s1", workdir: "/b", usedAt: "2026-10-02T00:00:00.000Z" });
    const list = touchRecentWorkdir({ serverId: "s1", workdir: "/a", usedAt: "2026-10-03T00:00:00.000Z" });
    expect(list.map((item) => item.workdir)).toEqual(["/a", "/b"]);
  });

  it("20 (§3.3-③ limit)", () => {
    for (let index = 0; index < RECENT_WORKDIRS_LIMIT + 5; index += 1) {
      touchRecentWorkdir({ serverId: "s1", workdir: `/w${index}`, usedAt: `2026-10-01T00:00:0${index % 10}.000Z` });
    }
    const list = loadRecentWorkdirs();
    expect(list.length).toBe(RECENT_WORKDIRS_LIMIT);
    expect(list[0].workdir).toBe(`/w${RECENT_WORKDIRS_LIMIT + 4}`);
  });

  it("return empty array", () => {
    localStorage.setItem(RECENT_WORKDIRS_KEY, "[1,2,3]");
    expect(loadRecentWorkdirs()).toEqual([]);
  });

  it("overall write", () => {
    const items = Array.from({ length: 30 }, (_, index) => ({
      serverId: "s1",
      workdir: `/w${index}`,
      usedAt: "2026-10-01T00:00:00.000Z",
    }));
    saveRecentWorkdirs(items);
    expect(loadRecentWorkdirs().length).toBe(RECENT_WORKDIRS_LIMIT);
  });
});

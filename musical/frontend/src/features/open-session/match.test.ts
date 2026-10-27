// S1.2 workdir 补全匹配的 vitest 覆盖。

import { describe, expect, it } from "vitest";

import type { RecentWorkdir } from "../../lib/storage/recentWorkdirs";
import { completionNote, filterRecents, listAllRecents } from "./match";

const RECENTS: RecentWorkdir[] = [
  { serverId: "srv_local", workdir: "~/Projects/conductor", usedAt: "2026-10-27T09:00:00.000Z" },
  { serverId: "srv_devbox", workdir: "~/Projects/baton", usedAt: "2026-10-26T14:30:00.000Z" },
  { serverId: "srv_local", workdir: "~/work/release", usedAt: "2026-10-24T18:22:00.000Z" },
];

describe("filterRecents", () => {
  it("大小写不敏感的子串匹配", () => {
    expect(filterRecents(RECENTS, "~/proj")).toHaveLength(2);
    expect(filterRecents(RECENTS, "~/PROJ")).toHaveLength(2);
  });

  it("单个命中", () => {
    const result = filterRecents(RECENTS, "baton");
    expect(result).toHaveLength(1);
    expect(result[0].serverId).toBe("srv_devbox");
  });

  it("空输入不弹补全（返回空）", () => {
    expect(filterRecents(RECENTS, "")).toHaveLength(0);
    expect(filterRecents(RECENTS, "   ")).toHaveLength(0);
  });

  it("无命中返回空", () => {
    expect(filterRecents(RECENTS, "/nonexistent")).toHaveLength(0);
  });
});

describe("BROWSE 降级", () => {
  it("全量返回最近记录，不过滤", () => {
    expect(listAllRecents(RECENTS)).toHaveLength(3);
    expect(listAllRecents(RECENTS).map((item) => item.workdir)).toEqual([
      "~/Projects/conductor",
      "~/Projects/baton",
      "~/work/release",
    ]);
  });
});

describe("completionNote", () => {
  it("脚注文案带命中数", () => {
    expect(completionNote(2)).toBe("2 local recents matched · podium has no FS API · history only");
  });
});

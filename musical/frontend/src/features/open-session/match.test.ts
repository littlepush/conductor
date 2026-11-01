// S1.2 workdir 补全匹配的 vitest 覆盖。

import { describe, expect, it } from "vitest";

import type { RecentWorkdir } from "../../lib/storage/recentWorkdirs";
import { completionNote, filterRecents, joinDirPath, lastSegmentOf, listAllRecents, parentDirectoryOf } from "./match";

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
  it("服务器目录可用：两组候选口径说明（走查批 G8）", () => {
    expect(completionNote(2, true)).toBe(
      "candidates = server directories (dirs only) · local recents pinned on top",
    );
  });

  it("服务器目录不可用：只剩本地组并说明（podium P3 落地前）", () => {
    expect(completionNote(2, false)).toBe(
      "2 local recents matched · server directory listing unavailable",
    );
  });
});

describe("parentDirectoryOf / lastSegmentOf", () => {
  it("取输入前缀的父目录与最后一段", () => {
    expect(parentDirectoryOf("~/Projects/con")).toBe("~/Projects");
    expect(lastSegmentOf("~/Projects/con")).toBe("con");
  });

  it("没有分隔符时返回 null（不查服务器目录）", () => {
    expect(parentDirectoryOf("proj")).toBeNull();
  });

  it("一级绝对路径查文件系统根：/ho → 父目录 /、前缀 ho", () => {
    expect(parentDirectoryOf("/ho")).toBe("/");
    expect(lastSegmentOf("/ho")).toBe("ho");
    expect(parentDirectoryOf("/home")).toBe("/");
  });

  it("单独的 ~ 查家目录：父目录 ~、前缀为空", () => {
    expect(parentDirectoryOf("~")).toBe("~");
    expect(lastSegmentOf("~")).toBe("");
  });

  it("~x 别名输入中返回 null（不做猜测式补全）", () => {
    expect(parentDirectoryOf("~x")).toBeNull();
  });
});

describe("joinDirPath", () => {
  it("根目录拼接不出现双斜杠", () => {
    expect(joinDirPath("/", "home")).toBe("/home");
    expect(joinDirPath("/", "usr")).toBe("/usr");
  });

  it("非根目录正常拼接", () => {
    expect(joinDirPath("~", "x")).toBe("~/x");
    expect(joinDirPath("~/Projects", "conductor")).toBe("~/Projects/conductor");
  });
});

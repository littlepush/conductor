

import { describe, expect, it } from "vitest";

import type { RecentWorkdir } from "../../lib/storage/recentWorkdirs";
import { completionNote, filterRecents, joinDirPath, lastSegmentOf, listAllRecents, parentDirectoryOf } from "./match";

const RECENTS: RecentWorkdir[] = [
  { serverId: "srv_local", workdir: "~/Projects/conductor", usedAt: "2026-10-27T09:00:00.000Z" },
  { serverId: "srv_devbox", workdir: "~/Projects/baton", usedAt: "2026-10-26T14:30:00.000Z" },
  { serverId: "srv_local", workdir: "~/work/release", usedAt: "2026-10-24T18:22:00.000Z" },
];

describe("filterRecents", () => {
  it("matches case-insensitive substrings", () => {
    expect(filterRecents(RECENTS, "~/proj")).toHaveLength(2);
    expect(filterRecents(RECENTS, "~/PROJ")).toHaveLength(2);
  });

  it("returns a single matching entry", () => {
    const result = filterRecents(RECENTS, "baton");
    expect(result).toHaveLength(1);
    expect(result[0].serverId).toBe("srv_devbox");
  });

  it("empty input (return empty)", () => {
    expect(filterRecents(RECENTS, "")).toHaveLength(0);
    expect(filterRecents(RECENTS, "   ")).toHaveLength(0);
  });

  it("without during return empty", () => {
    expect(filterRecents(RECENTS, "/nonexistent")).toHaveLength(0);
  });
});

describe("BROWSE fallback", () => {
  it("full return", () => {
    expect(listAllRecents(RECENTS)).toHaveLength(3);
    expect(listAllRecents(RECENTS).map((item) => item.workdir)).toEqual([
      "~/Projects/conductor",
      "~/Projects/baton",
      "~/work/release",
    ]);
  });
});

describe("completionNote", () => {
  it("server directory description (inspection batch G8)", () => {
    expect(completionNote(2, true)).toBe(
      "candidates = server directories (dirs only) · local recents pinned on top",
    );
  });

  it("server directory unavailable: only description (podium P3 before)", () => {
    expect(completionNote(2, false)).toBe(
      "2 local recents matched · server directory listing unavailable",
    );
  });
});

describe("parentDirectoryOf / lastSegmentOf", () => {
  it("get input before directory and last one section", () => {
    expect(parentDirectoryOf("~/Projects/con")).toBe("~/Projects");
    expect(lastSegmentOf("~/Projects/con")).toBe("con");
  });

  it("with when return null(server directory)", () => {
    expect(parentDirectoryOf("proj")).toBeNull();
  });

  it("splits a partial root-level file path into its parent directory and prefix", () => {
    expect(parentDirectoryOf("/ho")).toBe("/");
    expect(lastSegmentOf("/ho")).toBe("ho");
    expect(parentDirectoryOf("/home")).toBe("/");
  });

  it("~ directory: parent directory ~, before empty", () => {
    expect(parentDirectoryOf("~")).toBe("~");
    expect(lastSegmentOf("~")).toBe("");
  });

  it("~x input during return null()", () => {
    expect(parentDirectoryOf("~x")).toBeNull();
  });
});

describe("joinDirPath", () => {
  it("root directory", () => {
    expect(joinDirPath("/", "home")).toBe("/home");
    expect(joinDirPath("/", "usr")).toBe("/usr");
  });

  it("directory normal", () => {
    expect(joinDirPath("~", "x")).toBe("~/x");
    expect(joinDirPath("~/Projects", "conductor")).toBe("~/Projects/conductor");
  });
});

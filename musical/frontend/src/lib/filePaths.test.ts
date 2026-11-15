// lib/filePaths 单元测试（Issue #232）：isPlausibleFilePath 抽库后行为不变、
// Markdown 链接 href 判定（三种文件写法放行、其余交回默认 <a>）、
// splitViewerRoot 的 workdir 内外拆分（根外 = 所在目录为浏览根）。

import { describe, expect, it } from "vitest";

import { filePathFromHref, isPlausibleFilePath, splitViewerRoot } from "./filePaths";

describe("isPlausibleFilePath（抽库后口径不变）", () => {
  it("真路径放行（含中文文件名）", () => {
    expect(isPlausibleFilePath("/repo/src/main.py")).toBe(true);
    expect(isPlausibleFilePath("/Users/u/.agents/tmp/shots/截图 1.png")).toBe(false); // 含空格照旧过滤
    expect(isPlausibleFilePath("/repo/docs/计划.md")).toBe(true);
  });

  it("URL / glob / shell 元字符 / 纯数字 basename 照旧过滤", () => {
    expect(isPlausibleFilePath("https://example.com/a")).toBe(false);
    expect(isPlausibleFilePath("localhost:5173")).toBe(false);
    expect(isPlausibleFilePath("/repo/*.ts")).toBe(false);
    expect(isPlausibleFilePath("2>/dev/null;")).toBe(false);
    expect(isPlausibleFilePath("/repo/0.5")).toBe(false);
    expect(isPlausibleFilePath("/dev/null")).toBe(false);
    expect(isPlausibleFilePath("~/x/a.png")).toBe(false); // 工具 targets 是已展开绝对路径，~ 照旧过滤
  });
});

describe("filePathFromHref（Markdown 链接判定）", () => {
  it("/ 开头绝对路径 → 文件路径", () => {
    expect(filePathFromHref("/Users/me/.agents/tmp/x/shots/a.png")).toBe("/Users/me/.agents/tmp/x/shots/a.png");
  });

  it("~/ 与 ~user/ 家目录写法原样放行（家目录展开在服务端）", () => {
    expect(filePathFromHref("~/.agents/tmp/a.png")).toBe("~/.agents/tmp/a.png");
    expect(filePathFromHref("~alice/notes/a.md")).toBe("~alice/notes/a.md");
  });

  it("file:// 本地 URI 去掉 scheme；file://host 远程形态不放行", () => {
    expect(filePathFromHref("file:///Users/me/a.png")).toBe("/Users/me/a.png");
    expect(filePathFromHref("file://server/share/a.png")).toBeNull();
  });

  it("http(s) / 相对链接 / 锚点 / 空值交回默认 <a>", () => {
    expect(filePathFromHref("https://example.com")).toBeNull();
    expect(filePathFromHref("docs/readme.md")).toBeNull();
    expect(filePathFromHref("#section")).toBeNull();
    expect(filePathFromHref(undefined)).toBeNull();
  });

  it("含空格（%20 解码后）与非法编码过滤为非文件", () => {
    expect(filePathFromHref("/Users/me/a%20b.png")).toBeNull();
    expect(filePathFromHref("/Users/me/100%.png")).toBeNull();
  });
});

describe("splitViewerRoot（浏览根拆分）", () => {
  it("workdir 内 → root = workdir、rel = 相对路径", () => {
    expect(splitViewerRoot("/repo/src/a.ts", "/repo")).toEqual({ inside: true, root: "/repo", rel: "src/a.ts" });
    expect(splitViewerRoot("/repo", "/repo")).toEqual({ inside: true, root: "/repo", rel: "" });
    expect(splitViewerRoot("/repo/x", "/repo/")).toEqual({ inside: true, root: "/repo/", rel: "x" });
  });

  it("workdir 外 → root = 所在目录、rel = 文件名（含临时目录与 ~ 写法）", () => {
    expect(splitViewerRoot("/Users/me/.agents/tmp/x/shots/a.png", "/repo")).toEqual({
      inside: false,
      root: "/Users/me/.agents/tmp/x/shots",
      rel: "a.png",
    });
    expect(splitViewerRoot("~/.agents/tmp/a.png", "/repo")).toEqual({
      inside: false,
      root: "~/.agents/tmp",
      rel: "a.png",
    });
  });

  it("目录链接（尾斜杠）与根下直接文件的边界", () => {
    expect(splitViewerRoot("/Users/me/proj/", "/repo")).toEqual({
      inside: false,
      root: "/Users/me/proj",
      rel: "",
    });
    expect(splitViewerRoot("/notes.txt", "/repo")).toEqual({ inside: false, root: "/", rel: "notes.txt" });
  });
});

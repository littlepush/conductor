



import { describe, expect, it } from "vitest";

import { filePathFromHref, isPlausibleFilePath, splitViewerRoot } from "./filePaths";

describe("documented behavior", () => {
  it("accepts file paths, including non-ASCII names", () => {
    expect(isPlausibleFilePath("/repo/src/main.py")).toBe(true);
    expect(isPlausibleFilePath("/Users/u/.agents/tmp/shots/screen shot.png")).toBe(false);
    expect(isPlausibleFilePath("/repo/docs/naïve.md")).toBe(true);
  });

  it("URL / glob / shell / basename old filter", () => {
    expect(isPlausibleFilePath("https://example.com/a")).toBe(false);
    expect(isPlausibleFilePath("localhost:5173")).toBe(false);
    expect(isPlausibleFilePath("/repo/*.ts")).toBe(false);
    expect(isPlausibleFilePath("2>/dev/null;")).toBe(false);
    expect(isPlausibleFilePath("/repo/0.5")).toBe(false);
    expect(isPlausibleFilePath("/dev/null")).toBe(false);
    expect(isPlausibleFilePath("~/x/a.png")).toBe(false);
  });
});

describe("filePathFromHref(Markdown)", () => {
  it("/ path → file path", () => {
    expect(filePathFromHref("/Users/me/.agents/tmp/x/shots/a.png")).toBe("/Users/me/.agents/tmp/x/shots/a.png");
  });

  it("~/ and ~user/ directory unchanged (directory server)", () => {
    expect(filePathFromHref("~/.agents/tmp/a.png")).toBe("~/.agents/tmp/a.png");
    expect(filePathFromHref("~alice/notes/a.md")).toBe("~alice/notes/a.md");
  });

  it("file:// local URI scheme;file://host", () => {
    expect(filePathFromHref("file:///Users/me/a.png")).toBe("/Users/me/a.png");
    expect(filePathFromHref("file://server/share/a.png")).toBeNull();
  });

  it("http(s) / / anchor / empty default <a>", () => {
    expect(filePathFromHref("https://example.com")).toBeNull();
    expect(filePathFromHref("docs/readme.md")).toBeNull();
    expect(filePathFromHref("#section")).toBeNull();
    expect(filePathFromHref(undefined)).toBeNull();
  });

  it("contain empty cell (%20 after) and file", () => {
    expect(filePathFromHref("/Users/me/a%20b.png")).toBeNull();
    expect(filePathFromHref("/Users/me/100%.png")).toBeNull();
  });
});

describe("documented behavior", () => {
  it("workdir inside → root = workdir,rel = relative path", () => {
    expect(splitViewerRoot("/repo/src/a.ts", "/repo")).toEqual({ inside: true, root: "/repo", rel: "src/a.ts" });
    expect(splitViewerRoot("/repo", "/repo")).toEqual({ inside: true, root: "/repo", rel: "" });
    expect(splitViewerRoot("/repo/x", "/repo/")).toEqual({ inside: true, root: "/repo/", rel: "x" });
  });

  it("workdir → root = directory,rel = file (when directory and ~)", () => {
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

  it("directory link (trailing slash) and root under directly file", () => {
    expect(splitViewerRoot("/Users/me/proj/", "/repo")).toEqual({
      inside: false,
      root: "/Users/me/proj",
      rel: "",
    });
    expect(splitViewerRoot("/notes.txt", "/repo")).toEqual({ inside: false, root: "/", rel: "notes.txt" });
  });
});

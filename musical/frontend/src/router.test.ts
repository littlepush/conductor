// Route table (work item #271): /settings/debug maps to the Debug page between
// EXTENSIONS and ABOUT, and the mobile route tree has no debug entry — the
// Debug page is desktop-only.

import { describe, expect, it } from "vitest";
import type { RouteObject } from "react-router";

import { mobileRoutes } from "./mobile/routes";
import { router } from "./router";

function settingsChildren(): RouteObject[] {
  const root = router.routes.find((route) => route.path === "/") as RouteObject;
  const settings = root.children?.find((route) => route.path === "settings") as RouteObject;
  return settings.children ?? [];
}

describe("settings route table", () => {
  it("maps /settings/debug immediately before about", () => {
    const paths = settingsChildren().map((route) => route.path);
    expect(paths).toContain("debug");
    expect(paths.indexOf("debug")).toBe(paths.indexOf("about") - 1);
    expect(paths).not.toContain("servers");
  });
});

describe("mobile route table", () => {
  it("has no debug route", () => {
    const paths = (mobileRoutes.children ?? []).map((route) => route.path);
    expect(paths).not.toContain("debug");
    expect(paths).not.toContain("settings/debug");
  });
});

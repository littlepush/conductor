// 设置中心回跳路由记录（Issue #59 回归 + 2026-11-04 用户反馈回归）：
// - 记录入口是 rememberConsoleLocation（AppShell 的路由位置副作用调用），
//   不再是 hashchange 监听——react-router 的 hash history 底层用 pushState
//   改地址，应用内导航不触发 hashchange，旧实现拿到的永远是页面加载时的
//   旧值（用户实测：选 session 1 进设置回来变成 session 2）。
// - 关闭设置跳回最近一次控制台路由；没有记录落到 "/"。
// - /settings 及其子路径不更新记录（设置内切换子页不影响回跳目标）。
// - 前缀判断按路径段精确匹配（/settingsX 算控制台路由）。
// - sessionStorage 持久化：设置页里刷新（模块重载）后关闭仍回最后控制台路由。

import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

// returnPath 是模块级变量，resetModules + 动态 import 保证用例之间互不串扰
// （等价于各开一个页面）。
async function loadModule() {
  vi.resetModules();
  return await import("./returnPath");
}

describe("settings returnPath（关闭设置回来源路由）", () => {
  beforeEach(() => {
    window.sessionStorage.clear();
  });

  afterEach(() => {
    window.sessionStorage.clear();
  });

  it("记录会话路由后关闭 → 回到该会话（含 ?server= 参数）", async () => {
    const { rememberConsoleLocation, settingsReturnPath } = await loadModule();
    rememberConsoleLocation({ pathname: "/session/s1", search: "?server=srv_local" });
    expect(settingsReturnPath()).toBe("/session/s1?server=srv_local");
  });

  it("没有记录（应用直接打开在设置页）→ 关闭落到 /", async () => {
    const { settingsReturnPath } = await loadModule();
    expect(settingsReturnPath()).toBe("/");
  });

  it("设置内子页切换不更新记录", async () => {
    const { rememberConsoleLocation, settingsReturnPath } = await loadModule();
    rememberConsoleLocation({ pathname: "/session/s1", search: "?server=x" });
    rememberConsoleLocation({ pathname: "/settings", search: "" });
    rememberConsoleLocation({ pathname: "/settings/appearance", search: "" });
    rememberConsoleLocation({ pathname: "/settings/storage", search: "" });
    expect(settingsReturnPath()).toBe("/session/s1?server=x");
  });

  it("进设置前的最后一次控制台路由为准（多次切换会话）", async () => {
    const { rememberConsoleLocation, settingsReturnPath } = await loadModule();
    rememberConsoleLocation({ pathname: "/session/s1", search: "?server=x" });
    rememberConsoleLocation({ pathname: "/session/s2", search: "?server=x" });
    rememberConsoleLocation({ pathname: "/settings/servers", search: "" });
    rememberConsoleLocation({ pathname: "/session/s3", search: "?server=x" });
    expect(settingsReturnPath()).toBe("/session/s3?server=x");
  });

  it("前缀判断按路径段匹配：/settingsX 算控制台路由", async () => {
    const { rememberConsoleLocation, settingsReturnPath } = await loadModule();
    rememberConsoleLocation({ pathname: "/settingsX", search: "" });
    expect(settingsReturnPath()).toBe("/settingsX");
  });

  it("设置页里刷新（模块重载）→ 从 sessionStorage 读回最后控制台路由", async () => {
    const first = await loadModule();
    first.rememberConsoleLocation({ pathname: "/session/s9", search: "?server=x" });
    // 模拟刷新：内存清零，sessionStorage 保留（同标签页），模块重新加载读回
    const second = await loadModule();
    expect(second.settingsReturnPath()).toBe("/session/s9?server=x");
  });

  it("记录同步写 sessionStorage（下一次模块加载可读回）", async () => {
    const { rememberConsoleLocation } = await loadModule();
    rememberConsoleLocation({ pathname: "/session/s1", search: "?server=x" });
    expect(window.sessionStorage.getItem("conductor.settingsReturnPath")).toBe(
      "/session/s1?server=x",
    );
  });
});

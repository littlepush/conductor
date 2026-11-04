// Issue #59 回归测试：关闭设置时回到进入设置前的路由。
// - 从会话页（#/session/…）进设置再关闭 → 跳回该会话页；
// - 应用直接打开在设置页（无来源）→ 关闭落到 "/"；
// - 设置内切换子页不影响 returnPath（returnPath 不应被更新成设置页路径）；
// - 前缀判断按路径段精确匹配（#/settingsX 不算设置页，应被记为来源）。

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

// navigate 用桩接管：returnPath 的判定读的是 window.location.hash（jsdom），
// 与 react-router 实例无关，直接断言 navigate 的调用参数即可。
const navigateMock = vi.hoisted(() => vi.fn());

vi.mock("react-router", async (importOriginal) => {
  const actual = await importOriginal<typeof import("react-router")>();
  return { ...actual, useNavigate: () => navigateMock };
});

// fixture 机制恒关闭：设置壳正常渲染（loading 态会整壳返回 null）
vi.mock("../../lib/fixture", () => ({
  useFixture: () => ({ kind: "off" }) as never,
}));

/** 设置 window.location.hash 并触发 hashchange（SettingsShell 依赖该事件记录来源）。 */
function setHash(hash: string) {
  window.location.hash = hash;
  window.dispatchEvent(new HashChangeEvent("hashchange"));
}

/**
 * 每个用例单独加载 SettingsShell 模块：returnPath 是模块级变量，
 * resetModules + 动态 import 保证用例之间互不串扰（等价于各开一个页面）。
 */
async function renderShell() {
  // 模拟刷新的用例会连续加载两次：先卸载上一棵树，避免出现两个 Close settings
  cleanup();
  vi.resetModules();
  const { SettingsShell } = await import("./SettingsShell");
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={["/settings/appearance"]}>
        <SettingsShell />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

function clickClose() {
  fireEvent.click(screen.getByRole("button", { name: "Close settings" }));
}

describe("SettingsShell 关闭设置回来源路由（Issue #59）", () => {
  beforeEach(() => {
    navigateMock.mockClear();
    setHash("#/settings/appearance");
  });

  afterEach(() => {
    setHash("#/");
  });

  it("从会话页进设置再关闭 → 回到该会话页", async () => {
    setHash("#/session/s1");
    await renderShell();
    clickClose();
    expect(navigateMock).toHaveBeenCalledWith("/session/s1", { replace: true });
  });

  it("直接打开在设置页（无来源）→ 关闭落到 /", async () => {
    setHash("#/settings/servers");
    await renderShell();
    clickClose();
    expect(navigateMock).toHaveBeenCalledWith("/", { replace: true });
  });

  it("设置内切换子页不影响 returnPath", async () => {
    setHash("#/session/s1");
    await renderShell();
    setHash("#/settings/storage");
    setHash("#/settings/templates");
    clickClose();
    expect(navigateMock).toHaveBeenCalledWith("/session/s1", { replace: true });
  });

  it("前缀判断按路径段匹配：#/settingsX 算来源路径，不算设置页", async () => {
    setHash("#/settingsX");
    await renderShell();
    clickClose();
    expect(navigateMock).toHaveBeenCalledWith("/settingsX", { replace: true });
  });

  it("设置页里刷新（模块重载）→ 关闭仍回最后一次控制台路由（2026-11-04 用户反馈）", async () => {
    // 进入设置前最后一次控制台路由
    setHash("#/session/s9?server=x");
    await renderShell();
    // 进设置 + 模拟刷新：hash 停在设置页，sessionStorage 保留（同标签页），
    // 模块重载重新初始化时读回 sessionStorage 里的路由
    setHash("#/settings/appearance");
    await renderShell();
    clickClose();
    expect(navigateMock).toHaveBeenCalledWith("/session/s9?server=x", { replace: true });
  });
});

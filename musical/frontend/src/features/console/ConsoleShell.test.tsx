// 右栏折叠行为测试（2026-11-04 用户反馈缺陷修复）：
// 折叠此前按会话实例记忆（instanceUi store 内存态，实例键一变或实例清理就丢），
// 收起后会被切换会话 / 新建会话 / 实例上限淘汰 / 刷新等各种情况自动弹回展开。
// 现为全局唯一偏好（ui store + conductor.inspectorCollapsed 持久化）：
// 只有手动点击收展按钮才改变，任何导航、实例清理都保持。

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it } from "vitest";
import { MemoryRouter } from "react-router";

import { INSPECTOR_COLLAPSED_KEY } from "../../lib/storage/keys";
import { useInstanceUiStore } from "../../stores/instanceUi";
import { useUiStore } from "../../stores/ui";
import { InspectorSlot } from "./ConsoleShell";

function renderSlot() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={["/"]}>
        <InspectorSlot />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  localStorage.clear();
  useUiStore.setState({ skin: "terminal", density: "standard", inspectorCollapsed: false });
  useInstanceUiStore.setState({ byKey: {} });
});

describe("右栏折叠（全局持久化偏好）", () => {
  it("默认展开：渲染完整右栏面板", () => {
    const { container } = renderSlot();
    expect(container.querySelector('[data-layout="inspector"]')).not.toBeNull();
    expect(container.querySelector('[data-layout="inspector-strip"]')).toBeNull();
  });

  it("点击 Collapse panel 收起为窄轨，并持久化到本地存储", () => {
    const { container } = renderSlot();
    fireEvent.click(screen.getByRole("button", { name: "Collapse panel" }));
    expect(container.querySelector('[data-layout="inspector-strip"]')).not.toBeNull();
    expect(localStorage.getItem(INSPECTOR_COLLAPSED_KEY)).toBe("true");
  });

  it("收起后实例清理不再自动展开（回归：折叠不再按实例记忆）", () => {
    const { container } = renderSlot();
    fireEvent.click(screen.getByRole("button", { name: "Collapse panel" }));
    expect(container.querySelector('[data-layout="inspector-strip"]')).not.toBeNull();
    // 模拟实例卸载层清理：切换会话 / × 关闭 / 上限淘汰 / 刷新重建都会清掉
    // instanceUi 条目——旧实现的折叠记忆存在这里，一清右栏就弹回展开
    useInstanceUiStore.getState().save("srv_a/s1", { timelineScroll: 10 });
    useInstanceUiStore.getState().clear("srv_a/s1");
    // 收起状态不受影响
    expect(container.querySelector('[data-layout="inspector-strip"]')).not.toBeNull();
    expect(useUiStore.getState().inspectorCollapsed).toBe(true);
  });

  it("窄轨点击 Expand panel 复原展开，并写回本地存储", () => {
    useUiStore.getState().setInspectorCollapsed(true);
    const { container } = renderSlot();
    expect(container.querySelector('[data-layout="inspector-strip"]')).not.toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Expand panel" }));
    expect(container.querySelector('[data-layout="inspector"]')).not.toBeNull();
    expect(localStorage.getItem(INSPECTOR_COLLAPSED_KEY)).toBe("false");
  });
});

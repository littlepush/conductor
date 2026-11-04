// 右栏折叠行为测试（2026-11-04 用户反馈缺陷修复）：
// 折叠此前按会话实例记忆（instanceUi store 内存态，实例键一变或实例清理就丢），
// 收起后会被切换会话 / 新建会话 / 实例上限淘汰 / 刷新等各种情况自动弹回展开。
// 现为全局唯一偏好（ui store + conductor.inspectorCollapsed 持久化）：
// 只有手动点击收展按钮才改变，任何导航、实例清理都保持。

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { MemoryRouter } from "react-router";

import { INSPECTOR_COLLAPSED_KEY } from "../../lib/storage/keys";
import { useInstanceUiStore } from "../../stores/instanceUi";
import { useOpenSessionStore } from "../../stores/openSession";
import { usePanelsStore } from "../../stores/panels";
import { useServersStore } from "../../stores/servers";
import { useUiStore } from "../../stores/ui";
import { ConsoleShell, InspectorSlot } from "./ConsoleShell";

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
  usePanelsStore.setState({ byServer: {} });
  useServersStore.setState({ servers: [], activeServerId: null });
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

describe("收起态悬停展宽（2026-11-04 用户反馈定稿：窄栏 / 窄轨本体原地展宽，无第二份浮层）", () => {
  it("右栏窄轨：悬停满 0.5s 原地展宽出完整 inspector，移开收回", () => {
    vi.useFakeTimers();
    useUiStore.setState({ inspectorCollapsed: true });
    const { container } = renderSlot();
    const strip = container.querySelector('[data-layout="inspector-strip"]')!;
    // 未悬停：窄轨收拢（48px 形态，无展宽类）
    expect(strip.className).not.toContain("inspectorRailOpen");
    // React 的 onMouseEnter 由 mouseover 合成；假时钟推进后 act flush
    fireEvent.mouseOver(strip);
    act(() => {
      vi.advanceTimersByTime(400);
    });
    expect(strip.className).not.toContain("inspectorRailOpen");
    act(() => {
      vi.advanceTimersByTime(200);
    });
    // 展宽 = 同一个元素原地变化（不是另挂的浮层元素）
    expect(strip.className).toContain("inspectorRailOpen");
    // 展宽内容 = 完整 inspector（TURN / FILES 页签）
    expect(strip.querySelector('[role="tablist"]')).not.toBeNull();
    // 移开立即收回
    fireEvent.mouseOut(strip);
    expect(strip.className).not.toContain("inspectorRailOpen");
    vi.useRealTimers();
  });

  it("右栏展宽内容可操作：点击 FILES 页签生效且不收回（回归：点击即收回）", () => {
    vi.useFakeTimers();
    useUiStore.setState({ inspectorCollapsed: true });
    const { container } = renderSlot();
    const strip = container.querySelector('[data-layout="inspector-strip"]')!;
    fireEvent.mouseOver(strip);
    act(() => {
      vi.advanceTimersByTime(500);
    });
    expect(strip.className).toContain("inspectorRailOpen");
    // 旧版在浮层根上挂 onClickCapture，点击在捕获阶段就把浮层卸了，页签永远
    // 切不动；现在点击必须真正落到目标上
    const filesTab = strip.querySelector('[role="tab"][aria-selected="false"]')!;
    const filesName = filesTab.textContent ?? "";
    fireEvent.click(filesTab);
    expect(strip.querySelector('[role="tab"][aria-selected="true"]')!.textContent).toBe(filesName);
    // 点击后仍展宽（收回只由移开触发）
    expect(strip.className).toContain("inspectorRailOpen");
    vi.useRealTimers();
  });

  it("左栏窄栏：悬停满 0.5s 浮出展开态侧栏，移开收回", () => {
    vi.useFakeTimers();
    // jsdom 缺 ResizeObserver：时间线挂载需要（本用例只验浮层，桩成空实现）
    vi.stubGlobal("ResizeObserver", class {
      observe(): void {
        return undefined;
      }
      unobserve(): void {
        return undefined;
      }
      disconnect(): void {
        return undefined;
      }
    });
    useServersStore.setState({
      servers: [
        {
          id: "srv_local",
          name: "local",
          baseUrl: "http://127.0.0.1:4099",
          auth: { type: "none" },
          createdAt: "2026-11-04T10:00:00",
        },
      ],
      activeServerId: "srv_local",
    });
    usePanelsStore.setState({ byServer: { srv_local: { sidebarCollapsed: true } } });
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const { container } = render(
      <QueryClientProvider client={client}>
        <MemoryRouter initialEntries={["/"]}>
          <ConsoleShell />
        </MemoryRouter>
      </QueryClientProvider>,
    );
    const rail = container.querySelector('[data-layout="sidebar"]')!;
    // 收起态渲染窄栏（本体），未展宽
    expect(container.querySelector('[data-layout="sidebar-rail"]')).not.toBeNull();
    expect(rail.className).not.toContain("sidebarRailOpen");
    fireEvent.mouseOver(rail);
    act(() => {
      vi.advanceTimersByTime(500);
    });
    // 展宽 = 同一个窄栏元素原地变化（整棵树只有一份侧栏元素，无第二份）
    expect(rail.className).toContain("sidebarRailOpen");
    expect(container.querySelectorAll('[data-layout="sidebar"]').length).toBe(1);
    // 展宽内容 = 展开形态侧栏（非窄栏），NEW SESSION 入口可用
    expect(rail.querySelector('[data-layout="sidebar-rail"]')).toBeNull();
    // 展宽内容可操作（回归：旧版点击在捕获阶段卸载浮层，目标点击到不了）：
    // 点 NEW SESSION 真正打开 S1 弹窗，且展宽不收回（展开态入口是文字按钮，
    // 不是窄栏里的 aria-label 图标钮）
    const newSessionButton = Array.from(rail.querySelectorAll("button")).find(
      (button) => button.textContent?.includes("NEW SESSION"),
    )!;
    fireEvent.click(newSessionButton);
    expect(useOpenSessionStore.getState().open).toBe(true);
    expect(rail.className).toContain("sidebarRailOpen");
    fireEvent.mouseOut(rail);
    expect(rail.className).not.toContain("sidebarRailOpen");
    vi.useRealTimers();
  });

  it("点击收起后抑制悬停展宽：指针停在栏上不再浮回来，移开再进入才计时（回归）", () => {
    vi.useFakeTimers();
    vi.stubGlobal("ResizeObserver", class {
      observe(): void {
        return undefined;
      }
      unobserve(): void {
        return undefined;
      }
      disconnect(): void {
        return undefined;
      }
    });
    useServersStore.setState({
      servers: [
        {
          id: "srv_local",
          name: "local",
          baseUrl: "http://127.0.0.1:4099",
          auth: { type: "none" },
          createdAt: "2026-11-04T10:00:00",
        },
      ],
      activeServerId: "srv_local",
    });
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const { container } = render(
      <QueryClientProvider client={client}>
        <MemoryRouter initialEntries={["/"]}>
          <ConsoleShell />
        </MemoryRouter>
      </QueryClientProvider>,
    );
    // 展开态悬停（复现路径：展开态下指针已在栏内），点击折叠
    const collapseButton = container.querySelector('[aria-label="Collapse sidebar"]')!;
    fireEvent.click(collapseButton);
    const rail = container.querySelector('[data-layout="sidebar"]')!;
    expect(rail.querySelector('[data-layout="sidebar-rail"]')).not.toBeNull();
    // 指针没移开：即便 mousemove 也不计时，0.5s 后不展宽
    fireEvent.mouseMove(rail);
    act(() => {
      vi.advanceTimersByTime(2000);
    });
    expect(rail.className).not.toContain("sidebarRailOpen");
    expect(rail.querySelector('[data-layout="sidebar-rail"]')).not.toBeNull();
    // 移开再进入：恢复正常计时，0.5s 展宽
    fireEvent.mouseOut(rail);
    fireEvent.mouseOver(rail);
    act(() => {
      vi.advanceTimersByTime(500);
    });
    expect(rail.className).toContain("sidebarRailOpen");
    vi.useRealTimers();
  });

  it("右栏点击 Collapse panel 后抑制悬停展宽：指针停在轨上不浮回来，移开再进入才计时（回归）", () => {
    vi.useFakeTimers();
    const { container } = renderSlot();
    // 展开态点击收起：真实浏览器里 Chromium 会给静止指针下新挂载的窄轨
    // 补发 mouseenter 立即开始计时，不抑制的话 0.5s 后刚收起又在原地浮回
    fireEvent.click(screen.getByRole("button", { name: "Collapse panel" }));
    const strip = container.querySelector('[data-layout="inspector-strip"]')!;
    // 指针没移开：即便 mousemove 也不计时，0.5s 后不展宽
    fireEvent.mouseMove(strip);
    act(() => {
      vi.advanceTimersByTime(2000);
    });
    expect(strip.className).not.toContain("inspectorRailOpen");
    // 移开再进入：恢复正常计时，0.5s 展宽
    fireEvent.mouseOut(strip);
    fireEvent.mouseOver(strip);
    act(() => {
      vi.advanceTimersByTime(500);
    });
    expect(strip.className).toContain("inspectorRailOpen");
    vi.useRealTimers();
  });
});

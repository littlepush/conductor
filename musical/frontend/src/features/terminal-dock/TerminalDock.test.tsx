// TerminalDock 按实例保活渲染（多实例方案 §4.7 + 2026-11-06 多终端实例）：
// 面板开着时活着的终端体保持挂载——激活实例可见、其余 display:none
// （PTY 不断）；面板头页签条列出当前服务器的全部实例（local #N），
// 「+」新建实例、页签切换可见实例、页签 × 挂断单个实例；保活表缩编
// （服务器删除 / 收起全挂断）时终端体卸载并挂断（关 WS）；断线归因出
// 底部通栏状态条 + new session 显式重启（2026-11-07 重设计：归因结构化，
// 链路失效文案中性化，server online / offline 联动探活，Basic 按钮禁用）。
//
// xterm 与 WS 层整体 mock（本测试只关心渲染结构与时序，xterm 的 canvas
// 行为由走查覆盖）；探活打桩恒在线（状态条 server online 的数据源）；
// ResizeObserver 与 document.fonts 是 jsdom 缺的浏览器 API，打桩到测试进程里。

import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { TERMINAL_HEIGHT_KEY } from "../../lib/storage/keys";
import type { ServerEntry } from "../../lib/api/types";
import { useServersStore } from "../../stores/servers";
import { useTerminalSessionsStore, type TerminalInstanceRef } from "../../stores/terminalSessions";
import { TerminalDock } from "./TerminalDock";

vi.mock("../../lib/api/health", () => ({
  fetchHealth: vi.fn(async () => ({
    status: "ok",
    version: "test",
    protocol: 1,
    baton_version: "test",
  })),
}));

/** mock 出来的 WS 终端会话（记录建连 / 挂断，供挂断断言）。 */
interface MockSession {
  serverId: string;
  connected: boolean;
  closed: boolean;
}

const mocks = vi.hoisted(() => {
  const sessions: MockSession[] = [];
  /** 最近一次建连传入的 handlers（状态条测试触发 onError / onExit 用）。 */
  const lastHandlers: {
    current: {
      onExit?: (code: number) => void;
      onError?: (reason: string, message: string) => void;
    } | null;
  } = { current: null };
  return { sessions, lastHandlers };
});

vi.mock("@xterm/xterm", () => ({
  Terminal: class {
    options: Record<string, unknown>;
    cols = 80;
    rows = 24;
    constructor(options: Record<string, unknown>) {
      this.options = options;
    }
    loadAddon() {}
    open() {}
    focus() {}
    write() {}
    onData() {
      return { dispose: () => undefined };
    }
    dispose() {}
  },
}));

vi.mock("@xterm/addon-fit", () => ({
  FitAddon: class {
    fit() {}
  },
}));

vi.mock("../../lib/ws/terminal", () => ({
  TerminalSession: class {
    private readonly entry: ServerEntry;
    /** 本实例自己的记录（同服务器多实例时按记录区分，不按 serverId 找） */
    private record: MockSession | null = null;
    constructor(
      server: ServerEntry,
      handlers: {
        onExit?: (code: number) => void;
        onError?: (reason: string, message: string) => void;
      } = {},
    ) {
      this.entry = server;
      mocks.lastHandlers.current = handlers;
    }
    connect() {
      this.record = { serverId: this.entry.id, connected: true, closed: false };
      mocks.sessions.push(this.record);
    }
    close() {
      if (this.record) {
        this.record.closed = true;
      }
    }
    sendInput() {}
    resize() {}
  },
}));

class ResizeObserverStub {
  observe() {}
  unobserve() {}
  disconnect() {}
}

function makeServer(id: string, name: string): ServerEntry {
  return { id, name, baseUrl: "http://127.0.0.1:4099", auth: { type: "none" }, createdAt: "2026-10-30T00:00:00Z" };
}

const SERVER_A = makeServer("srv_a", "ALPHA");
const SERVER_B = makeServer("srv_b", "BRAVO");

function seedServers(activeId: string): void {
  useServersStore.setState({ servers: [SERVER_A, SERVER_B], activeServerId: activeId });
}

function inst(serverId: string, index: number): TerminalInstanceRef {
  return { id: `${serverId}#${index}`, serverId, index };
}

/** 渲染助手：断线状态条联动探活（useServersHealth）需要 react-query 上下文。 */
function renderDock(): ReturnType<typeof render> {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <TerminalDock />
    </QueryClientProvider>,
  );
}

/** 重置终端保活表（含编号计数器，各用例编号从 1 起）。 */
function resetTerminalSessions(state: Partial<{
  open: boolean;
  sessions: TerminalInstanceRef[];
  activeId: string | null;
  counters: Record<string, number>;
}> = {}): void {
  useTerminalSessionsStore.setState({ open: false, sessions: [], activeId: null, counters: {}, ...state });
}

describe("TerminalDock（终端按实例保活）", () => {
  beforeEach(() => {
    vi.stubGlobal("ResizeObserver", ResizeObserverStub);
    Object.defineProperty(document, "fonts", { value: { ready: Promise.resolve() }, configurable: true });
    mocks.sessions.length = 0;
    mocks.lastHandlers.current = null;
    seedServers("srv_a");
    resetTerminalSessions();
  });

  it("面板收起（open=false）不渲染终端面板", () => {
    const { container } = renderDock();
    expect(container.firstChild).toBeNull();
  });

  it("保活表里的每个实例一个终端体：激活的可见、其余 display:none", async () => {
    seedServers("srv_b");
    resetTerminalSessions({
      open: true,
      sessions: [inst("srv_a", 1), inst("srv_b", 1)],
      activeId: "srv_b#1",
      counters: { srv_a: 1, srv_b: 1 },
    });
    const { container } = renderDock();

    const paneA = container.querySelector('[data-instance-id="srv_a#1"]');
    const paneB = container.querySelector('[data-instance-id="srv_b#1"]');
    expect(paneA).not.toBeNull();
    expect(paneB).not.toBeNull();
    // jsdom 不注入 CSS 模块的样式表，显隐断言落在 class 上（paneHidden = display:none）
    expect((paneA as HTMLElement).className).toContain("paneHidden");
    expect((paneB as HTMLElement).className).not.toContain("paneHidden");
    // 页签条显示当前服务器（BRAVO）的实例编号；服务器名在 SERVER chip 里
    expect(screen.getByRole("tab", { name: "local #1" })).toBeTruthy();
    expect(screen.getAllByText("bravo").length).toBeGreaterThan(0);
    // 两台都建连（保活 = 挂着，隐藏的不挂断）
    await waitFor(() => expect(mocks.sessions.filter((s) => s.connected).length).toBe(2));
    expect(mocks.sessions.every((s) => !s.closed)).toBe(true);
  });

  it("页签条只列当前服务器的实例（local #N），顺序按编号稳定（不跟 LRU 走）", async () => {
    // sessions 是 LRU 顺序（#2 刚看过在表尾），页签条仍按创建顺序 #1 #2
    resetTerminalSessions({
      open: true,
      sessions: [inst("srv_a", 1), inst("srv_b", 1), inst("srv_a", 2)],
      activeId: "srv_a#2",
      counters: { srv_a: 2, srv_b: 1 },
    });
    renderDock();
    await waitFor(() => expect(mocks.sessions.length).toBe(3));
    const tabs = screen.getAllByRole("tab").map((tab) => tab.textContent?.trim());
    expect(tabs).toEqual(["local #1", "local #2"]);
    // 激活页签是 #2
    expect(screen.getByRole("tab", { name: "local #2" }).getAttribute("aria-selected")).toBe("true");
  });

  it("activeServer 不在保活表时 ensure 补位（面板开着即当前服务器必有终端）", async () => {
    resetTerminalSessions({ open: true });
    expect(useTerminalSessionsStore.getState().sessions).toEqual([]);
    renderDock();
    await waitFor(() =>
      expect(useTerminalSessionsStore.getState().sessions.map((item) => item.id)).toEqual(["srv_a#1"]),
    );
    expect(useTerminalSessionsStore.getState().activeId).toBe("srv_a#1");
  });

  it("「+」为当前服务器新建实例：新页签 local #2 可见，旧实例保活不挂断", async () => {
    resetTerminalSessions({ open: true });
    const { container } = renderDock();
    await waitFor(() => expect(screen.getByRole("tab", { name: "local #1" })).toBeTruthy());
    await waitFor(() => expect(mocks.sessions.length).toBe(1));

    fireEvent.click(screen.getByRole("button", { name: "New terminal session" }));
    await waitFor(() => expect(screen.getByRole("tab", { name: "local #2" })).toBeTruthy());
    await waitFor(() => expect(mocks.sessions.length).toBe(2));

    const pane1 = container.querySelector('[data-instance-id="srv_a#1"]') as HTMLElement;
    const pane2 = container.querySelector('[data-instance-id="srv_a#2"]') as HTMLElement;
    expect(pane1.className).toContain("paneHidden");
    expect(pane2.className).not.toContain("paneHidden");
    // 旧实例的 WS 不关（保活）
    expect(mocks.sessions.every((s) => !s.closed)).toBe(true);
  });

  it("点页签切换可见终端：两条 WS 都不断", async () => {
    resetTerminalSessions({
      open: true,
      sessions: [inst("srv_a", 1), inst("srv_a", 2)],
      activeId: "srv_a#2",
      counters: { srv_a: 2 },
    });
    const { container } = renderDock();
    await waitFor(() => expect(mocks.sessions.length).toBe(2));

    fireEvent.click(screen.getByRole("tab", { name: "local #1" }));
    const pane1 = container.querySelector('[data-instance-id="srv_a#1"]') as HTMLElement;
    const pane2 = container.querySelector('[data-instance-id="srv_a#2"]') as HTMLElement;
    expect(pane1.className).not.toContain("paneHidden");
    expect(pane2.className).toContain("paneHidden");
    expect(mocks.sessions.every((s) => !s.closed)).toBe(true);
  });

  it("页签 × 挂断对应实例（pane 移除、WS 关），激活同服务器剩余实例", async () => {
    resetTerminalSessions({
      open: true,
      sessions: [inst("srv_a", 1), inst("srv_a", 2)],
      activeId: "srv_a#2",
      counters: { srv_a: 2 },
    });
    const { container } = renderDock();
    await waitFor(() => expect(mocks.sessions.length).toBe(2));

    fireEvent.click(screen.getByRole("button", { name: "Close local #2" }));
    await waitFor(() => expect(container.querySelector('[data-instance-id="srv_a#2"]')).toBeNull());
    const pane1 = container.querySelector('[data-instance-id="srv_a#1"]') as HTMLElement;
    expect(pane1).not.toBeNull();
    expect(pane1.className).not.toContain("paneHidden");
    // 建连顺序 = pane 挂载顺序：sessions[0] 是 #1、 sessions[1] 是 #2
    expect(mocks.sessions[0].closed).toBe(false);
    expect(mocks.sessions[1].closed).toBe(true);
  });

  it("关掉同服务器最后一个实例：原地新建新编号实例（重启语义）", async () => {
    resetTerminalSessions({
      open: true,
      sessions: [inst("srv_a", 1)],
      activeId: "srv_a#1",
      counters: { srv_a: 1 },
    });
    const { container } = renderDock();
    await waitFor(() => expect(mocks.sessions.length).toBe(1));

    fireEvent.click(screen.getByRole("button", { name: "Close local #1" }));
    await waitFor(() => expect(screen.getByRole("tab", { name: "local #2" })).toBeTruthy());
    await waitFor(() => expect(mocks.sessions.length).toBe(2));
    // 旧实例挂断、新实例建连
    expect(mocks.sessions[0].closed).toBe(true);
    expect(mocks.sessions[1].closed).toBe(false);
    expect(container.querySelector('[data-instance-id="srv_a#2"]')).not.toBeNull();
  });

  it("保活表缩编（收起全挂断）时终端体卸载并关 WS", async () => {
    resetTerminalSessions({
      open: true,
      sessions: [inst("srv_a", 1), inst("srv_b", 1)],
      activeId: "srv_a#1",
      counters: { srv_a: 1, srv_b: 1 },
    });
    const { container } = renderDock();
    await waitFor(() => expect(mocks.sessions.length).toBe(2));

    // 收起 = 全挂断：面板消失、保活表清空、两条 WS 都关
    useTerminalSessionsStore.getState().setOpen(false);
    await waitFor(() => expect(container.querySelector("[data-instance-id]")).toBeNull());
    expect(useTerminalSessionsStore.getState().sessions).toEqual([]);
    expect(mocks.sessions.every((s) => s.closed)).toBe(true);
  });

  it("hangupServer 只卸载对应服务器的终端体（服务器删除联动）", async () => {
    seedServers("srv_b");
    resetTerminalSessions({
      open: true,
      sessions: [inst("srv_a", 1), inst("srv_b", 1)],
      activeId: "srv_b#1",
      counters: { srv_a: 1, srv_b: 1 },
    });
    const { container } = renderDock();
    await waitFor(() => expect(mocks.sessions.length).toBe(2));

    useTerminalSessionsStore.getState().hangupServer("srv_a");
    await waitFor(() => expect(container.querySelector('[data-instance-id="srv_a#1"]')).toBeNull());
    expect(container.querySelector('[data-instance-id="srv_b#1"]')).not.toBeNull();
    expect(mocks.sessions.find((s) => s.serverId === "srv_a")?.closed).toBe(true);
    expect(mocks.sessions.find((s) => s.serverId === "srv_b")?.closed).toBe(false);
  });

  it("断线归因（onError）出底部状态条：link lost + server online（联动探活），new session 显式重启", async () => {
    resetTerminalSessions({ open: true });
    const { container } = renderDock();
    await waitFor(() => expect(mocks.sessions.length).toBe(1));
    // 正常运行时无状态条
    expect(container.querySelector('[role="status"]')).toBeNull();

    // 心跳判死 / TCP 静默断开：TerminalSession 经 onError 归因（链路失效），
    // 文案中性，不带 server offline 字样；服务端状态联动探活（打桩恒在线）
    act(() => {
      mocks.lastHandlers.current?.onError?.("link-lost", "terminal link lost");
    });
    const bar = await waitFor(() => container.querySelector('[role="status"]'));
    expect(bar?.textContent).toContain("terminal link lost");
    expect(bar?.textContent).not.toContain("server offline");
    expect(bar?.textContent).toContain("server online");
    // 断线形态带 err 圆点
    expect(bar?.querySelector('[class*="resetDot"]')).not.toBeNull();

    // new session = 显式重启（重连即新终端，不自动重连）
    const before = mocks.sessions.length;
    fireEvent.click(screen.getByRole("button", { name: "new session" }));
    await waitFor(() => expect(mocks.sessions.length).toBe(before + 1));
    // 状态条随重启消失
    await waitFor(() => expect(container.querySelector('[role="status"]')).toBeNull());
  });

  it("exit 正常退出：session ended 状态条（无圆点），按钮可显式重启", async () => {
    resetTerminalSessions({ open: true });
    const { container } = renderDock();
    await waitFor(() => expect(mocks.sessions.length).toBe(1));

    act(() => {
      mocks.lastHandlers.current?.onExit?.(0);
    });
    const bar = await waitFor(() => container.querySelector('[role="status"]'));
    expect(bar?.textContent).toContain("session ended · code 0");
    // 中性信息形态：无 err 圆点
    expect(bar?.querySelector('[class*="resetDot"]')).toBeNull();
    const button = screen.getByRole("button", { name: "new session" }) as HTMLButtonElement;
    expect(button.disabled).toBe(false);
  });

  it("Basic 型不可用：状态条显示完整提示，new session 禁用（建连必然失败）", async () => {
    resetTerminalSessions({ open: true });
    const { container } = renderDock();
    await waitFor(() => expect(mocks.sessions.length).toBe(1));

    act(() => {
      mocks.lastHandlers.current?.onError?.(
        "basic-auth",
        "terminal unavailable: browser WebSocket cannot carry Basic auth — use Token auth for this server",
      );
    });
    const bar = await waitFor(() => container.querySelector('[role="status"]'));
    expect(bar?.textContent).toContain("terminal unavailable");
    const button = screen.getByRole("button", { name: "new session" }) as HTMLButtonElement;
    expect(button.disabled).toBe(true);
  });
});

describe("TerminalDock 拖拽调高（2026-11-04 用户反馈：默认高度太矮）", () => {
  beforeEach(() => {
    localStorage.clear();
    resetTerminalSessions({
      open: true,
      sessions: [inst("srv_a", 1)],
      activeId: "srv_a#1",
      counters: { srv_a: 1 },
    });
  });

  function dockEl(container: HTMLElement): HTMLElement {
    return container.querySelector('[data-layout="terminal-dock"]') as HTMLElement;
  }

  it("默认高度 = 定稿值 294；顶缘把手向上拖变高、向下拖收敛到下限，松手持久化", () => {
    const { container } = renderDock();
    const dock = dockEl(container);
    expect(dock.style.height).toBe("294px");

    const handle = container.querySelector('[role="separator"]')!;
    fireEvent.pointerDown(handle, { clientY: 500, pointerId: 1 });
    // 上拖 200 → 494（jsdom 视口 768，上限 608 不触发）
    fireEvent.pointerMove(handle, { clientY: 300, pointerId: 1 });
    expect(dock.style.height).toBe("494px");
    // 下拖到 94 → 收敛到下限 150
    fireEvent.pointerMove(handle, { clientY: 650, pointerId: 1 });
    expect(dock.style.height).toBe("150px");
    // 拖到很高 → 收敛到视口上限（innerHeight 768 - 160 = 608）
    fireEvent.pointerMove(handle, { clientY: 20, pointerId: 1 });
    expect(dock.style.height).toBe("608px");
    // 松手持久化最终值
    fireEvent.pointerUp(handle, { pointerId: 1 });
    expect(JSON.parse(localStorage.getItem(TERMINAL_HEIGHT_KEY) ?? "null")).toBe(608);
  });

  it("高度记忆在重新挂载时恢复；坏数据回落默认 294", () => {
    localStorage.setItem(TERMINAL_HEIGHT_KEY, JSON.stringify(420));
    const { container, unmount } = renderDock();
    expect(dockEl(container).style.height).toBe("420px");
    unmount();

    localStorage.setItem(TERMINAL_HEIGHT_KEY, JSON.stringify("garbage"));
    const second = renderDock();
    expect(dockEl(second.container).style.height).toBe("294px");
  });
});

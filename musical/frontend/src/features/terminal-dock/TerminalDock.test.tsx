// TerminalDock 按服务器保活渲染（多实例方案 §4.7 / 阶段 3 验证）：
// 面板开着时每台服务器的终端体保持挂载——当前服务器的可见、其余
// display:none（PTY 不断）；面板头显示当前服务器名；activeServer 不在
// 保活表时 ensure 补位；保活表缩编（服务器删除 / 收起全挂断）时终端体
// 卸载并挂断（关 WS）。
//
// xterm 与 WS 层整体 mock（本测试只关心渲染结构与时序，xterm 的 canvas
// 行为由走查覆盖）；ResizeObserver 与 document.fonts 是 jsdom 缺的浏览器
// API，打桩到测试进程里。

import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { TERMINAL_HEIGHT_KEY } from "../../lib/storage/keys";
import type { ServerEntry } from "../../lib/api/types";
import { useServersStore } from "../../stores/servers";
import { useTerminalSessionsStore } from "../../stores/terminalSessions";
import { TerminalDock } from "./TerminalDock";

/** mock 出来的 WS 终端会话（记录建连 / 挂断，供挂断断言）。 */
interface MockSession {
  serverId: string;
  connected: boolean;
  closed: boolean;
}

const mocks = vi.hoisted(() => {
  const sessions: MockSession[] = [];
  return { sessions };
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
    constructor(server: ServerEntry) {
      this.entry = server;
    }
    connect() {
      mocks.sessions.push({ serverId: this.entry.id, connected: true, closed: false });
    }
    close() {
      const session = mocks.sessions.find((item) => item.serverId === this.entry.id && !item.closed);
      if (session) {
        session.closed = true;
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

describe("TerminalDock（终端按服务器保活）", () => {
  beforeEach(() => {
    vi.stubGlobal("ResizeObserver", ResizeObserverStub);
    Object.defineProperty(document, "fonts", { value: { ready: Promise.resolve() }, configurable: true });
    mocks.sessions.length = 0;
    seedServers("srv_a");
    useTerminalSessionsStore.setState({ open: false, sessions: [] });
  });

  it("面板收起（open=false）不渲染终端面板", () => {
    const { container } = render(<TerminalDock />);
    expect(container.firstChild).toBeNull();
  });

  it("保活表里的每台服务器一个终端体：当前可见、其余 display:none", async () => {
    seedServers("srv_b");
    useTerminalSessionsStore.setState({ open: true, sessions: ["srv_a", "srv_b"] });
    const { container } = render(<TerminalDock />);

    const paneA = container.querySelector('[data-server-id="srv_a"]');
    const paneB = container.querySelector('[data-server-id="srv_b"]');
    expect(paneA).not.toBeNull();
    expect(paneB).not.toBeNull();
    // jsdom 不注入 CSS 模块的样式表，显隐断言落在 class 上（paneHidden = display:none）
    expect((paneA as HTMLElement).className).toContain("paneHidden");
    expect((paneB as HTMLElement).className).not.toContain("paneHidden");
    // 面板头显示当前服务器名（BRAVO → bravo；SERVER chip 里也有一份，一并命中）
    expect(screen.getAllByText("bravo").length).toBeGreaterThan(0);
    // 两台都建连（保活 = 挂着，隐藏的不挂断）
    await waitFor(() => expect(mocks.sessions.filter((s) => s.connected).length).toBe(2));
    expect(mocks.sessions.every((s) => !s.closed)).toBe(true);
  });

  it("activeServer 不在保活表时 ensure 补位（面板开着即当前服务器的终端必在）", async () => {
    useTerminalSessionsStore.setState({ open: true, sessions: [] });
    expect(useTerminalSessionsStore.getState().sessions).toEqual([]);
    render(<TerminalDock />);
    await waitFor(() =>
      expect(useTerminalSessionsStore.getState().sessions).toEqual(["srv_a"]),
    );
  });

  it("保活表缩编（收起全挂断）时终端体卸载并关 WS", async () => {
    useTerminalSessionsStore.setState({ open: true, sessions: ["srv_a", "srv_b"] });
    const { container } = render(<TerminalDock />);
    await waitFor(() => expect(mocks.sessions.length).toBe(2));

    // 收起 = 全挂断：面板消失、保活表清空、两条 WS 都关
    useTerminalSessionsStore.getState().setOpen(false);
    await waitFor(() => expect(container.querySelector('[data-server-id]')).toBeNull());
    expect(useTerminalSessionsStore.getState().sessions).toEqual([]);
    expect(mocks.sessions.every((s) => s.closed)).toBe(true);
  });

  it("hangupServer 只卸载对应服务器的终端体（服务器删除联动）", async () => {
    seedServers("srv_b");
    useTerminalSessionsStore.setState({ open: true, sessions: ["srv_a", "srv_b"] });
    const { container } = render(<TerminalDock />);
    await waitFor(() => expect(mocks.sessions.length).toBe(2));

    useTerminalSessionsStore.getState().hangupServer("srv_a");
    await waitFor(() => expect(container.querySelector('[data-server-id="srv_a"]')).toBeNull());
    expect(container.querySelector('[data-server-id="srv_b"]')).not.toBeNull();
    expect(mocks.sessions.find((s) => s.serverId === "srv_a")?.closed).toBe(true);
    expect(mocks.sessions.find((s) => s.serverId === "srv_b")?.closed).toBe(false);
  });
});

describe("TerminalDock 拖拽调高（2026-11-04 用户反馈：默认高度太矮）", () => {
  beforeEach(() => {
    localStorage.clear();
  });

  function dockEl(container: HTMLElement): HTMLElement {
    return container.querySelector('[data-layout="terminal-dock"]') as HTMLElement;
  }

  it("默认高度 = 定稿值 294；顶缘把手向上拖变高、向下拖收敛到下限，松手持久化", () => {
    useTerminalSessionsStore.setState({ open: true, sessions: ["srv_a"] });
    const { container } = render(<TerminalDock />);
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
    useTerminalSessionsStore.setState({ open: true, sessions: ["srv_a"] });
    const { container, unmount } = render(<TerminalDock />);
    expect(dockEl(container).style.height).toBe("420px");
    unmount();

    localStorage.setItem(TERMINAL_HEIGHT_KEY, JSON.stringify("garbage"));
    const second = render(<TerminalDock />);
    expect(dockEl(second.container).style.height).toBe("294px");
  });
});

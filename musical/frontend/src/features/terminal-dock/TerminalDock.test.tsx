






//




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


interface MockSession {
  serverId: string;
  connected: boolean;
  closed: boolean;
}

const mocks = vi.hoisted(() => {
  const sessions: MockSession[] = [];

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


function renderDock(): ReturnType<typeof render> {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <TerminalDock />
    </QueryClientProvider>,
  );
}


function resetTerminalSessions(state: Partial<{
  open: boolean;
  sessions: TerminalInstanceRef[];
  activeId: string | null;
  counters: Record<string, number>;
}> = {}): void {
  useTerminalSessionsStore.setState({ open: false, sessions: [], activeId: null, counters: {}, ...state });
}

describe("TerminalDock per-instance keep-alive", () => {
  beforeEach(() => {
    vi.stubGlobal("ResizeObserver", ResizeObserverStub);
    Object.defineProperty(document, "fonts", { value: { ready: Promise.resolve() }, configurable: true });
    mocks.sessions.length = 0;
    mocks.lastHandlers.current = null;
    seedServers("srv_a");
    resetTerminalSessions();
  });

  it("panel collapse (open=false) panel", () => {
    const { container } = renderDock();
    expect(container.firstChild).toBeNull();
  });

  it("remaining display:none", async () => {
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

    expect((paneA as HTMLElement).className).toContain("paneHidden");
    expect((paneB as HTMLElement).className).not.toContain("paneHidden");

    expect(screen.getByRole("tab", { name: "local #1" })).toBeTruthy();
    expect(screen.getAllByText("bravo").length).toBeGreaterThan(0);

    await waitFor(() => expect(mocks.sessions.filter((s) => s.connected).length).toBe(2));
    expect(mocks.sessions.every((s) => !s.closed)).toBe(true);
  });

  it("only column current server (local #N), order (LRU run)", async () => {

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

    expect(screen.getByRole("tab", { name: "local #2" }).getAttribute("aria-selected")).toBe("true");
  });

  it("creates a terminal for the active server when the panel is open", async () => {
    resetTerminalSessions({ open: true });
    expect(useTerminalSessionsStore.getState().sessions).toEqual([]);
    renderDock();
    await waitFor(() =>
      expect(useTerminalSessionsStore.getState().sessions.map((item) => item.id)).toEqual(["srv_a#1"]),
    );
    expect(useTerminalSessionsStore.getState().activeId).toBe("srv_a#1");
  });

  it("creates a new terminal tab without closing the existing instance", async () => {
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

    expect(mocks.sessions.every((s) => !s.closed)).toBe(true);
  });

  it("switches the visible terminal without closing either connection", async () => {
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

  it("tab × (pane remove,WS), server", async () => {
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

    expect(mocks.sessions[0].closed).toBe(false);
    expect(mocks.sessions[1].closed).toBe(true);
  });

  it("server last new create new (restart)", async () => {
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

    expect(mocks.sessions[0].closed).toBe(true);
    expect(mocks.sessions[1].closed).toBe(false);
    expect(container.querySelector('[data-instance-id="srv_a#2"]')).not.toBeNull();
  });

  it("() when WS", async () => {
    resetTerminalSessions({
      open: true,
      sessions: [inst("srv_a", 1), inst("srv_b", 1)],
      activeId: "srv_a#1",
      counters: { srv_a: 1, srv_b: 1 },
    });
    const { container } = renderDock();
    await waitFor(() => expect(mocks.sessions.length).toBe(2));


    useTerminalSessionsStore.getState().setOpen(false);
    await waitFor(() => expect(container.querySelector("[data-instance-id]")).toBeNull());
    expect(useTerminalSessionsStore.getState().sessions).toEqual([]);
    expect(mocks.sessions.every((s) => s.closed)).toBe(true);
  });

  it("hangupServer only server (server delete synchronize)", async () => {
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

  it("(onError) state item:link lost + server online(),new session restart", async () => {
    resetTerminalSessions({ open: true });
    const { container } = renderDock();
    await waitFor(() => expect(mocks.sessions.length).toBe(1));

    expect(container.querySelector('[role="status"]')).toBeNull();



    act(() => {
      mocks.lastHandlers.current?.onError?.("link-lost", "terminal link lost");
    });
    const bar = await waitFor(() => container.querySelector('[role="status"]'));
    expect(bar?.textContent).toContain("terminal link lost");
    expect(bar?.textContent).not.toContain("server offline");
    expect(bar?.textContent).toContain("server online");

    expect(bar?.querySelector('[class*="resetDot"]')).not.toBeNull();


    const before = mocks.sessions.length;
    fireEvent.click(screen.getByRole("button", { name: "new session" }));
    await waitFor(() => expect(mocks.sessions.length).toBe(before + 1));

    await waitFor(() => expect(container.querySelector('[role="status"]')).toBeNull());
  });

  it("exit normal exit:session ended state item (without), button restart", async () => {
    resetTerminalSessions({ open: true });
    const { container } = renderDock();
    await waitFor(() => expect(mocks.sessions.length).toBe(1));

    act(() => {
      mocks.lastHandlers.current?.onExit?.(0);
    });
    const bar = await waitFor(() => container.querySelector('[role="status"]'));
    expect(bar?.textContent).toContain("session ended · code 0");

    expect(bar?.querySelector('[class*="resetDot"]')).toBeNull();
    const button = screen.getByRole("button", { name: "new session" }) as HTMLButtonElement;
    expect(button.disabled).toBe(false);
  });

  it("Basic state item show complete notice,new session disable (failure)", async () => {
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

describe("TerminalDock (2026-11-04 user default height)", () => {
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

  it("default height = 294; under under", () => {
    const { container } = renderDock();
    const dock = dockEl(container);
    expect(dock.style.height).toBe("294px");

    const handle = container.querySelector('[role="separator"]')!;
    fireEvent.pointerDown(handle, { clientY: 500, pointerId: 1 });

    fireEvent.pointerMove(handle, { clientY: 300, pointerId: 1 });
    expect(dock.style.height).toBe("494px");

    fireEvent.pointerMove(handle, { clientY: 650, pointerId: 1 });
    expect(dock.style.height).toBe("150px");

    fireEvent.pointerMove(handle, { clientY: 20, pointerId: 1 });
    expect(dock.style.height).toBe("608px");

    fireEvent.pointerUp(handle, { pointerId: 1 });
    expect(JSON.parse(localStorage.getItem(TERMINAL_HEIGHT_KEY) ?? "null")).toBe(608);
  });

  it("height again mount when restore; default 294", () => {
    localStorage.setItem(TERMINAL_HEIGHT_KEY, JSON.stringify(420));
    const { container, unmount } = renderDock();
    expect(dockEl(container).style.height).toBe("420px");
    unmount();

    localStorage.setItem(TERMINAL_HEIGHT_KEY, JSON.stringify("garbage"));
    const second = renderDock();
    expect(dockEl(second.container).style.height).toBe("294px");
  });
});

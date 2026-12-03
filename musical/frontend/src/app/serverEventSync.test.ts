









import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, render, screen } from "@testing-library/react";
import { createElement } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { MemoryRouter, useLocation } from "react-router";

import { Sidebar } from "../features/console/Sidebar";
import { listOpenedSessions } from "../lib/api/openedSessions";
import type { ServerEntry, SessionItem } from "../lib/api/types";
import { queryClient, queryKeys } from "../lib/query";
import { connectionCount, resetConnectionsForTest } from "../lib/ws/client";
import { EMPTY_DRAFT, useDraftStore } from "../stores/draft";
import { useOpenedSessionsStore } from "../stores/openedSessions";
import { useServersStore } from "../stores/servers";
import { installServerEventSync } from "./serverEventSync";

vi.mock("../lib/api/openedSessions");
vi.mock("../features/settings/hooks", () => ({
  useServersHealth: (servers: unknown[]) =>
    servers.map(() => ({
      kind: "ok",
      info: { status: "ok", version: "test", protocol: 1, baton_version: "test" },
      latencyMs: 1,
    })),
}));


class FakeWebSocket {
  static instances: FakeWebSocket[] = [];
  readyState = 0;
  onopen: (() => void) | null = null;
  onmessage: ((event: { data: string }) => void) | null = null;
  onerror: (() => void) | null = null;
  onclose: (() => void) | null = null;
  readonly sent: string[] = [];
  closed = false;

  constructor(readonly url: string) {
    FakeWebSocket.instances.push(this);
  }

  send(data: string): void {
    this.sent.push(data);
  }

  close(): void {
    this.closed = true;
  }

  doOpen(): void {
    this.readyState = 1;
    this.onopen?.();
  }

  receive(frame: unknown): void {
    this.onmessage?.({ data: JSON.stringify(frame) });
  }

  doClose(): void {
    this.readyState = 3;
    this.onclose?.();
  }
}

const SERVER: ServerEntry = {
  id: "srv_ev",
  name: "ev",
  baseUrl: "http://ev.local",
  auth: { type: "none" },
  createdAt: "2026-11-08T00:00:00.000Z",
};
const REMOTE: ServerEntry = {
  id: "srv_remote",
  name: "remote",
  baseUrl: "http://remote.invalid",
  auth: { type: "none" },
  createdAt: "2026-11-08T00:00:00.000Z",
};

let cleanup: (() => void) | null = null;

beforeEach(() => {
  vi.useFakeTimers();
  vi.clearAllMocks();
  FakeWebSocket.instances = [];
  vi.stubGlobal("WebSocket", FakeWebSocket);
  resetConnectionsForTest();
  useServersStore.setState({ servers: [SERVER], activeServerId: SERVER.id });
  useOpenedSessionsStore.setState({ items: [] });
  useDraftStore.setState({ drafts: {} });
});

afterEach(() => {
  cleanup?.();
  cleanup = null;
  vi.unstubAllGlobals();
  vi.useRealTimers();
});

function install(): FakeWebSocket {
  cleanup = installServerEventSync();
  const ws = FakeWebSocket.instances[0];
  ws.doOpen();
  return ws;
}

function RouteProbe() {
  const location = useLocation();
  return createElement(
    "output",
    { "aria-label": "current route" },
    `${location.pathname}${location.search}`,
  );
}

function sessionItem(sessionId: string, title: string): SessionItem {
  return {
    session_id: sessionId,
    title,
    default_provider: "opencode",
    default_workdir: "/repo",
    default_model: null,
    created_at: "2026-11-08T00:00:00.000Z",
    updated_at: "2026-11-08T00:00:00.000Z",
    last_turn_created_at: "2026-11-08T00:00:00.000Z",
    first_template_name: null,
    active_turn: null,
  };
}

describe("server event synchronization", () => {
  it("subscribes only to the current Podium when stale servers are present", () => {
    useServersStore.setState({
      servers: [SERVER, REMOTE],
      activeServerId: SERVER.id,
    });

    install();

    expect(FakeWebSocket.instances).toHaveLength(1);
    expect(FakeWebSocket.instances[0].url).toContain("ev.local");
    expect(FakeWebSocket.instances[0].url).not.toContain("remote.invalid");
  });

  it("sessions_changed(deleted): + list query 2s throttle expired", async () => {
    useOpenedSessionsStore.setState({
      items: [{ serverId: SERVER.id, sid: "cs_gone", openedAt: "2026-11-08T00:00:00.000Z" }],
    });
    const invalidateSpy = vi.spyOn(queryClient, "invalidateQueries").mockResolvedValue(undefined);
    const ws = install();
    ws.receive({ frame: "sessions_changed", action: "deleted", session_id: "cs_gone" });

    expect(useOpenedSessionsStore.getState().items).toEqual([]);

    expect(invalidateSpy).not.toHaveBeenCalled();
    await vi.advanceTimersByTimeAsync(2_000);
    expect(invalidateSpy).toHaveBeenCalledWith({ queryKey: [SERVER.id, "sessions"] });
  });

  it("sessions_changed(created): only invalidate list, throttle window", async () => {
    const invalidateSpy = vi.spyOn(queryClient, "invalidateQueries").mockResolvedValue(undefined);
    const ws = install();
    ws.receive({ frame: "sessions_changed", action: "created", session_id: "cs_new" });
    ws.receive({ frame: "sessions_changed", action: "created", session_id: "cs_new2" });
    expect(useOpenedSessionsStore.getState().items).toEqual([]);
    await vi.advanceTimersByTimeAsync(2_000);
    expect(invalidateSpy).toHaveBeenCalledTimes(1);
    expect(invalidateSpy).toHaveBeenCalledWith({ queryKey: [SERVER.id, "sessions"] });
  });

  it("opened_sessions_changed(registered): follow server new list + invalidate list", async () => {
    vi.mocked(listOpenedSessions).mockResolvedValue({
      items: [
        { session_id: "cs_1", opened_at: "2026-11-08T01:00:00.000Z" },
        { session_id: "cs_2", opened_at: "2026-11-08T02:00:00.000Z" },
      ],
      total: 2,
    });
    const invalidateSpy = vi.spyOn(queryClient, "invalidateQueries").mockResolvedValue(undefined);
    const ws = install();
    ws.receive({
      frame: "opened_sessions_changed",
      action: "registered",
      session_id: "cs_2",
      opened_at: "2026-11-08T02:00:00.000Z",
    });

    await vi.advanceTimersByTimeAsync(0);
    expect(useOpenedSessionsStore.getState().items.map((item) => item.sid)).toEqual(["cs_2", "cs_1"]);
    await vi.advanceTimersByTimeAsync(2_000);
    expect(invalidateSpy).toHaveBeenCalledWith({ queryKey: [SERVER.id, "sessions"] });
  });

  it("API creation events add the session to the sidebar without changing route or draft", async () => {
    const currentDraft = {
      ...EMPTY_DRAFT,
      text: "keep this draft",
      workdir: "/repo/current",
      updatedAt: 42,
    };
    useDraftStore.setState({ drafts: { cs_current: currentDraft } });
    useOpenedSessionsStore.setState({
      items: [
        {
          serverId: SERVER.id,
          sid: "cs_current",
          openedAt: "2026-11-08T01:00:00.000Z",
        },
      ],
    });
    vi.mocked(listOpenedSessions).mockResolvedValue({
      items: [
        { session_id: "cs_api", opened_at: "2026-11-08T02:00:00.000Z" },
        { session_id: "cs_current", opened_at: "2026-11-08T01:00:00.000Z" },
      ],
      total: 2,
    });

    const client = new QueryClient({
      defaultOptions: { queries: { retry: false, staleTime: Number.POSITIVE_INFINITY } },
    });
    client.setQueryData(queryKeys.sessions(SERVER.id), {
      items: [
        sessionItem("cs_current", "Current session"),
        sessionItem("cs_api", "API-created session"),
      ],
      total: 2,
    });
    render(
      createElement(
        QueryClientProvider,
        { client },
        createElement(
          MemoryRouter,
          { initialEntries: [`/session/cs_current?server=${SERVER.id}`] },
          createElement(Sidebar),
          createElement(RouteProbe),
        ),
      ),
    );
    expect(screen.queryByText("API-created session")).toBeNull();

    const ws = install();
    await act(async () => {
      ws.receive({ frame: "sessions_changed", action: "created", session_id: "cs_api" });
      ws.receive({
        frame: "opened_sessions_changed",
        action: "registered",
        session_id: "cs_api",
        opened_at: "2026-11-08T02:00:00.000Z",
      });
      await vi.advanceTimersByTimeAsync(0);
    });

    expect(screen.getByText("API-created session")).toBeTruthy();
    expect(screen.getByLabelText("current route").textContent).toBe(
      `/session/cs_current?server=${SERVER.id}`,
    );
    expect(useDraftStore.getState().drafts.cs_current).toEqual(currentDraft);
  });

  it("opened_sessions_changed(removed): follow server new list, list", async () => {
    vi.mocked(listOpenedSessions).mockResolvedValue({ items: [], total: 0 });
    const invalidateSpy = vi.spyOn(queryClient, "invalidateQueries").mockResolvedValue(undefined);
    const ws = install();
    ws.receive({ frame: "opened_sessions_changed", action: "removed", session_id: "cs_x" });
    await vi.advanceTimersByTimeAsync(0);
    expect(useOpenedSessionsStore.getState().items).toEqual([]);
    await vi.advanceTimersByTimeAsync(2_000);
    expect(invalidateSpy).not.toHaveBeenCalled();
  });

  it("providers_changed:metadata query 2s throttle expired (Issue #178 after provider immediately when optional)", async () => {
    const invalidateSpy = vi.spyOn(queryClient, "invalidateQueries").mockResolvedValue(undefined);
    const ws = install();
    ws.receive({
      frame: "providers_changed",
      providers: [{ name: "codex", available: true }],
    });
    expect(invalidateSpy).not.toHaveBeenCalled();
    await vi.advanceTimersByTimeAsync(2_000);

    expect(invalidateSpy).toHaveBeenCalledWith({ queryKey: [SERVER.id, "metadata"] });


    ws.receive({
      frame: "providers_changed",
      providers: [{ name: "codex", available: false }],
    });
    await vi.advanceTimersByTimeAsync(2_000);
    expect(invalidateSpy).toHaveBeenCalledTimes(2);
  });

  it("metadata_updated:metadata query 2s throttle expired (Issue #184 each provider completed immediately when update)", async () => {
    const invalidateSpy = vi.spyOn(queryClient, "invalidateQueries").mockResolvedValue(undefined);
    const ws = install();
    ws.receive({
      frame: "metadata_updated",
      provider: "codex",
      ok: true,
      collected_at: "2026-11-13T00:00:00.000Z",
    });
    expect(invalidateSpy).not.toHaveBeenCalled();
    await vi.advanceTimersByTimeAsync(2_000);


    expect(invalidateSpy).toHaveBeenCalledWith({ queryKey: [SERVER.id, "metadata"] });
  });

  it("reconnect restore:onReconnected and new ()", async () => {
    vi.mocked(listOpenedSessions).mockResolvedValue({ items: [], total: 0 });
    const invalidateSpy = vi.spyOn(queryClient, "invalidateQueries").mockResolvedValue(undefined);
    cleanup = installServerEventSync();
    const first = FakeWebSocket.instances[0];
    first.doOpen();
    first.doClose();

    await vi.advanceTimersByTimeAsync(1_200);
    const second = FakeWebSocket.instances[1];
    expect(second.url).toContain("ev.local");
    second.doOpen();
    expect(vi.mocked(listOpenedSessions)).toHaveBeenCalledTimes(1);
    await vi.advanceTimersByTimeAsync(2_000);
    expect(invalidateSpy).toHaveBeenCalledWith({ queryKey: [SERVER.id, "sessions"] });
  });

  it("cleanup closes the current Podium subscription", () => {
    const ws = install();
    cleanup?.();
    cleanup = null;
    expect(ws.closed).toBe(true);
    expect(connectionCount()).toBe(0);
  });
});

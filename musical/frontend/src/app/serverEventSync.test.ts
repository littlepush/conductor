









import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { listOpenedSessions } from "../lib/api/openedSessions";
import type { ServerEntry } from "../lib/api/types";
import { queryClient } from "../lib/query";
import { connectionCount, resetConnectionsForTest } from "../lib/ws/client";
import { useOpenedSessionsStore } from "../stores/openedSessions";
import { useServersStore } from "../stores/servers";
import { installServerEventSync } from "./serverEventSync";

vi.mock("../lib/api/openedSessions");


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

let cleanup: (() => void) | null = null;

beforeEach(() => {
  vi.useFakeTimers();
  vi.clearAllMocks();
  FakeWebSocket.instances = [];
  vi.stubGlobal("WebSocket", FakeWebSocket);
  resetConnectionsForTest();
  useServersStore.setState({ servers: [SERVER], activeServerId: SERVER.id });
  useOpenedSessionsStore.setState({ items: [] });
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

describe("server event synchronization", () => {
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
    second.doOpen();
    expect(vi.mocked(listOpenedSessions)).toHaveBeenCalledTimes(1);
    await vi.advanceTimersByTimeAsync(2_000);
    expect(invalidateSpy).toHaveBeenCalledWith({ queryKey: [SERVER.id, "sessions"] });
  });

  it("server delete", () => {
    const ws = install();
    useServersStore.setState({ servers: [], activeServerId: null });
    expect(ws.closed).toBe(true);
    expect(connectionCount()).toBe(0);
  });
});

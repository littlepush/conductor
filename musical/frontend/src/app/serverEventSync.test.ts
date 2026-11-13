// 会话列表实时同步接线测试（api.md §7 服务器作用域通知帧）：
// - sessions_changed(deleted)：清单镜像立即移除（dropLocal）+ 列表查询 2s 节流失效；
// - sessions_changed(created)：只失效列表（无清单动作）；
// - opened_sessions_changed(registered)：按服务器刷新清单镜像 + 失效列表
//   （新条目的侧栏渲染需要会话元数据）；
// - 断线重连恢复：onReconnected 触发一次失效 + 清单刷新（补齐断线期间的遗漏）；
// - 服务器从清单删除：退订并断开其连接；
// - providers_changed：2s 节流失效该服务器的 metadata 查询（Issue #178，
//   provider 可用性变化 → provider / model 下拉自动重拉）。

import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { listOpenedSessions } from "../lib/api/openedSessions";
import type { ServerEntry } from "../lib/api/types";
import { queryClient } from "../lib/query";
import { connectionCount, resetConnectionsForTest } from "../lib/ws/client";
import { useOpenedSessionsStore } from "../stores/openedSessions";
import { useServersStore } from "../stores/servers";
import { installServerEventSync } from "./serverEventSync";

vi.mock("../lib/api/openedSessions");

/** 假 WebSocket：与 client.test.ts 同构（记录发出的帧，测试手动触发 open / 收帧 / 断线）。 */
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

describe("serverEventSync 接线", () => {
  it("sessions_changed(deleted)：清单立即移除 + 列表查询 2s 节流失效", async () => {
    useOpenedSessionsStore.setState({
      items: [{ serverId: SERVER.id, sid: "cs_gone", openedAt: "2026-11-08T00:00:00.000Z" }],
    });
    const invalidateSpy = vi.spyOn(queryClient, "invalidateQueries").mockResolvedValue(undefined);
    const ws = install();
    ws.receive({ frame: "sessions_changed", action: "deleted", session_id: "cs_gone" });
    // dropLocal 立即生效（不等节流）
    expect(useOpenedSessionsStore.getState().items).toEqual([]);
    // 列表失效节流 trailing 2s
    expect(invalidateSpy).not.toHaveBeenCalled();
    await vi.advanceTimersByTimeAsync(2_000);
    expect(invalidateSpy).toHaveBeenCalledWith({ queryKey: [SERVER.id, "sessions"] });
  });

  it("sessions_changed(created)：只失效列表，不动清单；节流窗口内多帧合并一次", async () => {
    const invalidateSpy = vi.spyOn(queryClient, "invalidateQueries").mockResolvedValue(undefined);
    const ws = install();
    ws.receive({ frame: "sessions_changed", action: "created", session_id: "cs_new" });
    ws.receive({ frame: "sessions_changed", action: "created", session_id: "cs_new2" });
    expect(useOpenedSessionsStore.getState().items).toEqual([]);
    await vi.advanceTimersByTimeAsync(2_000);
    expect(invalidateSpy).toHaveBeenCalledTimes(1);
    expect(invalidateSpy).toHaveBeenCalledWith({ queryKey: [SERVER.id, "sessions"] });
  });

  it("opened_sessions_changed(registered)：按服务器刷新清单 + 失效列表", async () => {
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
    // 清单镜像以服务端响应重建（异步多拍落定）
    await vi.advanceTimersByTimeAsync(0);
    expect(useOpenedSessionsStore.getState().items.map((item) => item.sid)).toEqual(["cs_2", "cs_1"]);
    await vi.advanceTimersByTimeAsync(2_000);
    expect(invalidateSpy).toHaveBeenCalledWith({ queryKey: [SERVER.id, "sessions"] });
  });

  it("opened_sessions_changed(removed)：按服务器刷新清单，不失效列表", async () => {
    vi.mocked(listOpenedSessions).mockResolvedValue({ items: [], total: 0 });
    const invalidateSpy = vi.spyOn(queryClient, "invalidateQueries").mockResolvedValue(undefined);
    const ws = install();
    ws.receive({ frame: "opened_sessions_changed", action: "removed", session_id: "cs_x" });
    await vi.advanceTimersByTimeAsync(0);
    expect(useOpenedSessionsStore.getState().items).toEqual([]);
    await vi.advanceTimersByTimeAsync(2_000);
    expect(invalidateSpy).not.toHaveBeenCalled();
  });

  it("providers_changed：metadata 查询 2s 节流失效（Issue #178 后装 provider 即时可选）", async () => {
    const invalidateSpy = vi.spyOn(queryClient, "invalidateQueries").mockResolvedValue(undefined);
    const ws = install();
    ws.receive({
      frame: "providers_changed",
      providers: [{ name: "codex", available: true }],
    });
    expect(invalidateSpy).not.toHaveBeenCalled();
    await vi.advanceTimersByTimeAsync(2_000);
    // 前缀匹配 [serverId, "metadata"]：全部 workdir 变体一起重拉
    expect(invalidateSpy).toHaveBeenCalledWith({ queryKey: [SERVER.id, "metadata"] });
    // 第二帧落在新的节流窗口：再失效一次（同窗口内的多帧才合并，与 sessions
    // 失效的节流相互独立，互不挤占）
    ws.receive({
      frame: "providers_changed",
      providers: [{ name: "codex", available: false }],
    });
    await vi.advanceTimersByTimeAsync(2_000);
    expect(invalidateSpy).toHaveBeenCalledTimes(2);
  });

  it("metadata_updated：metadata 查询 2s 节流失效（Issue #184 逐 provider 重采完成即时更新）", async () => {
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
    // 与 providers_changed 同一节流通道：前缀匹配 [serverId, "metadata"]，
    // ProvidersPage（同键）与 Composer 下拉一起重拉，拼装命中毫秒级返回
    expect(invalidateSpy).toHaveBeenCalledWith({ queryKey: [SERVER.id, "metadata"] });
  });

  it("断线重连恢复：onReconnected 触发失效与清单刷新（补齐断线期间的遗漏）", async () => {
    vi.mocked(listOpenedSessions).mockResolvedValue({ items: [], total: 0 });
    const invalidateSpy = vi.spyOn(queryClient, "invalidateQueries").mockResolvedValue(undefined);
    cleanup = installServerEventSync();
    const first = FakeWebSocket.instances[0];
    first.doOpen(); // 首连不触发
    first.doClose();
    // 默认退避 1s 起步：推进后重连
    await vi.advanceTimersByTimeAsync(1_200);
    const second = FakeWebSocket.instances[1];
    second.doOpen();
    expect(vi.mocked(listOpenedSessions)).toHaveBeenCalledTimes(1);
    await vi.advanceTimersByTimeAsync(2_000);
    expect(invalidateSpy).toHaveBeenCalledWith({ queryKey: [SERVER.id, "sessions"] });
  });

  it("服务器从清单删除：退订并断开连接", () => {
    const ws = install();
    useServersStore.setState({ servers: [], activeServerId: null });
    expect(ws.closed).toBe(true);
    expect(connectionCount()).toBe(0);
  });
});

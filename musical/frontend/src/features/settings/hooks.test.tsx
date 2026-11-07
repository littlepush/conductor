// useServerStatus 聚合规则单测（2026-11-07 断线呈现重设计 §四-A）：
// 探活判定服务端可达性，WS 数据通道广播判定推送链路，两套状态源独立聚合——
// ok×无通道→online / ok×closed→reconnecting / fail→offline / pending→online；
// fixture 态不发请求直接读固定值（offline / online 两态，无 reconnecting）。

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { renderHook, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("../../lib/api/health", () => ({
  fetchHealth: vi.fn(),
}));

// 连接状态注册表打桩：聚合逻辑只依赖 lastConnectionState / onConnectionState
// 两个入口，不需要真实 WS 建连
vi.mock("../../lib/ws/client", () => ({
  lastConnectionState: vi.fn(() => null),
  onConnectionState: vi.fn(() => () => {}),
}));

import { fetchHealth } from "../../lib/api/health";
import { lastConnectionState, onConnectionState } from "../../lib/ws/client";
import { useServerStatus, type FixtureHealth } from "./hooks";
import type { HealthInfo, ServerEntry } from "../../lib/api/types";

const SERVER: ServerEntry = {
  id: "srv_1",
  name: "local",
  baseUrl: "http://127.0.0.1:4099",
  auth: { type: "token", token: "test-token" },
  createdAt: "2026-11-07T00:00:00Z",
};

const HEALTH: HealthInfo = {
  status: "ok",
  version: "0.0.0",
  protocol: 1,
  baton_version: "0.0.0",
};

function wrapper({ children }: { children: React.ReactNode }) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}

beforeEach(() => {
  vi.mocked(fetchHealth).mockReset();
  vi.mocked(lastConnectionState).mockReset();
  vi.mocked(lastConnectionState).mockReturnValue(null);
  vi.mocked(onConnectionState).mockClear();
});

describe("useServerStatus 聚合规则", () => {
  it("探活成功 + 无通道订阅 → online（带版本与延迟）", async () => {
    vi.mocked(fetchHealth).mockResolvedValue(HEALTH);
    const { result } = renderHook(() => useServerStatus([SERVER], null), { wrapper });
    // pending 也记 online，等探活决出后再断言载荷
    await waitFor(() => expect(result.current[0]?.info).not.toBeNull());
    expect(result.current[0]).toMatchObject({ kind: "online", info: HEALTH });
    expect(typeof result.current[0]?.latencyMs).toBe("number");
  });

  it("探活成功 + 数据通道 closed → reconnecting（服务端仍可达）", async () => {
    vi.mocked(fetchHealth).mockResolvedValue(HEALTH);
    vi.mocked(lastConnectionState).mockReturnValue("closed");
    const { result } = renderHook(() => useServerStatus([SERVER], null), { wrapper });
    await waitFor(() => expect(result.current[0]?.kind).toBe("reconnecting"));
    expect(result.current[0]).toMatchObject({ kind: "reconnecting", info: HEALTH });
  });

  it("探活失败 → offline（唯一的「服务端断线」判定）", async () => {
    vi.mocked(fetchHealth).mockRejectedValue(new Error("unreachable"));
    const { result } = renderHook(() => useServerStatus([SERVER], null), { wrapper });
    await waitFor(() => expect(result.current[0]?.kind).toBe("offline"));
  });

  it("探活未决（首次请求进行中）→ online（避免开页闪红），info 为空", () => {
    vi.mocked(fetchHealth).mockReturnValue(new Promise(() => {}));
    const { result } = renderHook(() => useServerStatus([SERVER], null), { wrapper });
    expect(result.current[0]).toEqual({ kind: "online", info: null, latencyMs: null });
  });

  it("fixture 态：ok → online、fail → offline，不发探活请求", () => {
    const fixture: Record<string, FixtureHealth> = {
      [SERVER.id]: { ok: true, info: HEALTH },
    };
    const { result } = renderHook(() => useServerStatus([SERVER], fixture), { wrapper });
    expect(result.current[0]).toMatchObject({ kind: "online", info: HEALTH });
    expect(vi.mocked(fetchHealth)).not.toHaveBeenCalled();

    const failing: Record<string, FixtureHealth> = { [SERVER.id]: { ok: false } };
    const failingResult = renderHook(() => useServerStatus([SERVER], failing), { wrapper });
    expect(failingResult.result.current[0]).toEqual({ kind: "offline" });
  });

  it("逐服务器订阅连接状态广播（每台服务器一个订阅）", () => {
    const other: ServerEntry = { ...SERVER, id: "srv_2" };
    renderHook(() => useServerStatus([SERVER, other], null), { wrapper });
    expect(vi.mocked(onConnectionState)).toHaveBeenCalledWith("srv_1", expect.any(Function));
    expect(vi.mocked(onConnectionState)).toHaveBeenCalledWith("srv_2", expect.any(Function));
  });
});

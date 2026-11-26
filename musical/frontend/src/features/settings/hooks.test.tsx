




import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { renderHook, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("../../lib/api/health", () => ({
  fetchHealth: vi.fn(),
}));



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

describe("useServerStatus aggregation", () => {
  it("success + without → online(and)", async () => {
    vi.mocked(fetchHealth).mockResolvedValue(HEALTH);
    const { result } = renderHook(() => useServerStatus([SERVER], null), { wrapper });

    await waitFor(() =>
      expect(result.current[0]).toMatchObject({
        kind: "online",
        info: HEALTH,
        latencyMs: expect.any(Number),
      }),
    );
  });

  it("success + closed → reconnecting(server)", async () => {
    vi.mocked(fetchHealth).mockResolvedValue(HEALTH);
    vi.mocked(lastConnectionState).mockReturnValue("closed");
    const { result } = renderHook(() => useServerStatus([SERVER], null), { wrapper });
    await waitFor(() => expect(result.current[0]?.kind).toBe("reconnecting"));
    expect(result.current[0]).toMatchObject({ kind: "reconnecting", info: HEALTH });
  });

  it("reports the server as offline when the health check fails", async () => {
    vi.mocked(fetchHealth).mockRejectedValue(new Error("unreachable"));
    const { result } = renderHook(() => useServerStatus([SERVER], null), { wrapper });
    await waitFor(() => expect(result.current[0]?.kind).toBe("offline"));
  });

  it("(request during)→ online(),info empty", () => {
    vi.mocked(fetchHealth).mockReturnValue(new Promise(() => {}));
    const { result } = renderHook(() => useServerStatus([SERVER], null), { wrapper });
    expect(result.current[0]).toEqual({ kind: "online", info: null, latencyMs: null });
  });

  it("fixture state:ok → online,fail → offline, request", () => {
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

  it("each server state broadcast (server)", () => {
    const other: ServerEntry = { ...SERVER, id: "srv_2" };
    renderHook(() => useServerStatus([SERVER, other], null), { wrapper });
    expect(vi.mocked(onConnectionState)).toHaveBeenCalledWith("srv_1", expect.any(Function));
    expect(vi.mocked(onConnectionState)).toHaveBeenCalledWith("srv_2", expect.any(Function));
  });
});

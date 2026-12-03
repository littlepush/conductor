








import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { OpenSessionModal } from "./OpenSessionModal";
import type { SessionItem } from "../../lib/api/types";
import { saveRecentWorkdirs } from "../../lib/storage/recentWorkdirs";
import { useOpenedSessionsStore } from "../../stores/openedSessions";
import { useOpenSessionStore } from "../../stores/openSession";
import { initServers, useServersStore } from "../../stores/servers";


vi.mock("../../lib/api/sessions", () => ({
  listSessions: vi.fn(),
  deleteSession: vi.fn(),
}));


vi.mock("../../lib/api/health", () => ({
  fetchHealth: vi.fn(async () => ({
    status: "ok",
    version: "test",
    protocol: 1,
    baton_version: "test",
  })),
}));

import { deleteSession, listSessions } from "../../lib/api/sessions";

const SERVER = {
  id: "srv_test",
  name: "Local",
  baseUrl: "http://127.0.0.1:4099",
  auth: { kind: "none" } as never,
  createdAt: "2026-11-03T00:00:00.000Z",
};

function sessionItem(sid: string, title: string): SessionItem {
  return {
    session_id: sid,
    title,
    default_provider: "opencode",
    default_workdir: "/tmp",
    default_model: null,
    created_at: "2026-11-03T10:00:00.000Z",
    updated_at: "2026-11-03T11:00:00.000Z",
    active_turn: null,
    last_turn_status: "completed",
  };
}

function renderModal() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter>
        <OpenSessionModal />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  window.localStorage.clear();
  useServersStore.setState({ servers: [SERVER], activeServerId: SERVER.id });
  useOpenSessionStore.setState({ open: true, tab: "blank" });
  useOpenedSessionsStore.setState({ items: [] });

  const allSessions = Array.from({ length: 7 }, (_, index) => sessionItem(`cs_${index}`, `会话 ${index} 号`));
  vi.mocked(listSessions).mockImplementation(async (_server, paging) => {
    const query = (paging?.q ?? "").toLowerCase();
    const filtered = query
      ? allSessions.filter(
          (item) => item.title.toLowerCase().includes(query) || item.session_id.toLowerCase().includes(query),
        )
      : allSessions;
    return { items: filtered.slice(0, paging?.limit ?? 50), total: filtered.length };
  });
  vi.mocked(deleteSession).mockResolvedValue(null);
});

describe("S1 NEW BLANK entry point", () => {
  it("CREATE in input empty workdir disable", () => {
    renderModal();
    const create = screen.getByRole("button", { name: /create/i }) as HTMLButtonElement;
    expect(create.disabled).toBe(true);

    expect(create.closest("div")).toContain(screen.getByLabelText("workdir"));
    expect(screen.queryByText(/^SERVER$/)).toBeNull();
    expect(screen.queryByText("Local")).toBeNull();
  });

  it("= input", () => {

    saveRecentWorkdirs([{ serverId: SERVER.id, workdir: "~/projects/conductor", usedAt: "2026-11-03T00:00:00.000Z" }]);

    useOpenSessionStore.setState({ open: false, tab: "blank" });
    renderModal();
    act(() => {
      useOpenSessionStore.setState({ open: true, tab: "blank" });
    });

    const input = screen.getByLabelText("workdir") as HTMLInputElement;
    fireEvent.change(input, { target: { value: "~/proj" } });
    const option = screen.getByRole("option");
    expect(option.textContent).toContain("~/projects/conductor");
    fireEvent.click(option);


    expect(input.value).toBe("~/projects/conductor");
    expect(screen.queryByRole("listbox")).toBeNull();
    expect((screen.getByRole("button", { name: /create/i }) as HTMLButtonElement).disabled).toBe(false);
  });
});

describe("S1 OPEN HISTORY entry point", () => {
  beforeEach(() => {
    useOpenSessionStore.setState({ open: true, tab: "history" });
  });

  it("with workdir input; list 5", async () => {
    renderModal();
    expect(screen.queryByLabelText("workdir")).toBeNull();
    await waitFor(() => expect(listSessions).toHaveBeenCalled());
    await waitFor(() => expect(screen.getAllByRole("button", { name: /^Delete session/ })).toHaveLength(5));
    expect(listSessions).toHaveBeenCalledWith(SERVER, { limit: 5 });
    expect(screen.getByText(/of 7 sessions/)).not.toBeNull();
  });

  it("after q server request", async () => {
    renderModal();
    await waitFor(() => expect(listSessions).toHaveBeenCalled());
    fireEvent.change(screen.getByLabelText("Search sessions"), { target: { value: "gif" } });
    await waitFor(() => expect(listSessions).toHaveBeenCalledWith(SERVER, { limit: 5, q: "gif" }));
  });

  it("ignores a saved remote target when searching", async () => {
    window.localStorage.setItem(
      "conductor.servers",
      JSON.stringify({
        version: 1,
        items: [
          {
            id: "srv_local",
            name: "LOCAL",
            baseUrl: window.location.origin,
            auth: { type: "none" },
            createdAt: "2026-11-03T00:00:00.000Z",
          },
          {
            id: "srv_remote",
            name: "REMOTE",
            baseUrl: "http://remote.invalid",
            auth: { type: "none" },
            createdAt: "2026-11-03T00:00:00.000Z",
          },
        ],
      }),
    );
    window.localStorage.setItem("conductor.activeServer", JSON.stringify("srv_remote"));
    initServers(window.location.origin, "/web/");

    renderModal();
    await waitFor(() => expect(listSessions).toHaveBeenCalled());
    fireEvent.change(screen.getByLabelText("Search sessions"), { target: { value: "local" } });
    await waitFor(() => {
      expect(listSessions).toHaveBeenLastCalledWith(
        expect.objectContaining({ id: "srv_local", baseUrl: window.location.origin }),
        { limit: 5, q: "local" },
      );
    });
    expect(
      vi.mocked(listSessions).mock.calls.every(([server]) => server.baseUrl === window.location.origin),
    ).toBe(true);
  });

  it("deletes a session from the current Podium and refreshes the list", async () => {
    renderModal();
    await waitFor(() => expect(screen.getAllByRole("button", { name: /^Delete session/ })).toHaveLength(5));
    fireEvent.click(screen.getAllByRole("button", { name: /^Delete session/ })[0]);
    await waitFor(() => expect(deleteSession).toHaveBeenCalledWith(SERVER, "cs_0"));

    await waitFor(() => expect(vi.mocked(listSessions).mock.calls.length).toBeGreaterThanOrEqual(2));
  });

  it("open of session (limit = 5 + open count)", async () => {
    useOpenedSessionsStore.setState({
      items: [{ serverId: SERVER.id, sid: "cs_0", openedAt: "2026-11-05T00:00:00.000Z" }],
    });
    renderModal();
    await waitFor(() => expect(listSessions).toHaveBeenCalledWith(SERVER, { limit: 6 }));
    await waitFor(() => expect(screen.getAllByRole("button", { name: /^Delete session/ })).toHaveLength(5));

    expect(screen.queryByText("会话 0 号")).toBeNull();
    expect(screen.getByText("会话 1 号")).not.toBeNull();
    expect(screen.getByText(/of 7 sessions/)).not.toBeNull();
  });

  it("opens the selected session", async () => {
    useOpenedSessionsStore.setState({
      items: [{ serverId: SERVER.id, sid: "cs_0", openedAt: "2026-11-05T00:00:00.000Z" }],
    });
    renderModal();
    await waitFor(() => expect(listSessions).toHaveBeenCalled());
    fireEvent.change(screen.getByLabelText("Search sessions"), { target: { value: "会话" } });
    await waitFor(() => expect(listSessions).toHaveBeenCalledWith(SERVER, { limit: 6, q: "会话" }));
    await waitFor(() => expect(screen.getAllByRole("button", { name: /^Delete session/ })).toHaveLength(5));
    expect(screen.queryByText("会话 0 号")).toBeNull();
  });

  it("ignores stale opened-session records from another Podium", async () => {
    useOpenedSessionsStore.setState({
      items: [{ serverId: "srv_other", sid: "cs_0", openedAt: "2026-11-05T00:00:00.000Z" }],
    });
    renderModal();
    await waitFor(() => expect(listSessions).toHaveBeenCalledWith(SERVER, { limit: 5 }));
    await waitFor(() => expect(screen.getAllByRole("button", { name: /^Delete session/ })).toHaveLength(5));
    expect(screen.getByText("会话 0 号")).not.toBeNull();
  });

  it("all session open → empty state description all sessions are open", async () => {
    useOpenedSessionsStore.setState({
      items: Array.from({ length: 7 }, (_, index) => ({
        serverId: SERVER.id,
        sid: `cs_${index}`,
        openedAt: "2026-11-05T00:00:00.000Z",
      })),
    });
    renderModal();
    await waitFor(() => expect(listSessions).toHaveBeenCalledWith(SERVER, { limit: 12 }));
    await waitFor(() => expect(screen.getByText("all sessions are open")).not.toBeNull());
    expect(screen.queryByRole("button", { name: /^Delete session/ })).toBeNull();
  });
});

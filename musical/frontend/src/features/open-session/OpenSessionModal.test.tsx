// S1 打开会话弹窗入口批改的回归测试（2026-11-03 用户反馈）：
// - NEW BLANK：CREATE 在输入行内（浮层盖不住）；点选补全候选 = 填入 + 浮层收起
//   且不因候选重算复弹（根因回归：点选后浮层立刻重现，CREATE 永远被盖住）；
// - OPEN HISTORY：无 workdir 输入；列表最多 5 条（total 注明总数）；搜索走
//   GET /api/sessions?q=（服务端，不在本地过滤）；行尾 ✕ 调 DELETE /api/sessions/{sid}；
// - 2026-11-05：已打开的会话不再列出（侧栏已有入口）——本服务器已打开的被过滤、
//   拉取条数补足过滤量（limit = 5 + 已打开数）、全部已打开时空态说明 all sessions
//   are open、其他服务器的已打开条目不影响本服务器列表。

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { OpenSessionModal } from "./OpenSessionModal";
import type { SessionItem } from "../../lib/api/types";
import { saveRecentWorkdirs } from "../../lib/storage/recentWorkdirs";
import { useOpenedSessionsStore } from "../../stores/openedSessions";
import { useOpenSessionStore } from "../../stores/openSession";
import { useServersStore } from "../../stores/servers";

// 会话接口打桩：断言调用形态（q / limit / delete）即可，不启真实服务
vi.mock("../../lib/api/sessions", () => ({
  listSessions: vi.fn(),
  deleteSession: vi.fn(),
}));

// 探活恒在线（历史查询的 enabled 依赖 serverOnline）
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
  // 默认桩按真实服务端口径实现（?limit= 截断、?q= 全表过滤），列表层只渲染返回的条目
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

describe("S1 NEW BLANK 入口", () => {
  it("CREATE 在输入行内；空 workdir 禁用", () => {
    renderModal();
    const create = screen.getByRole("button", { name: /create/i }) as HTMLButtonElement;
    expect(create.disabled).toBe(true);
    // CREATE 与 workdir 输入同行（浮层绝对定位在输入下方，盖不住行内按钮）
    expect(create.closest("div")).toContain(screen.getByLabelText("workdir"));
  });

  it("点选补全候选 = 填入输入且浮层收起，不再复弹", () => {
    // 预置一条最近记录：输入 "~" 前缀时它作为候选出现（saveRecentWorkdirs 负责信封格式）
    saveRecentWorkdirs([{ serverId: SERVER.id, workdir: "~/projects/conductor", usedAt: "2026-11-03T00:00:00.000Z" }]);
    // 先以关闭态挂载，再打开：弹窗的“打开 = 重读最近 workdir”迁移才会跑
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

    // 填入 + 浮层消失；即使输入框失焦/重渲染也不复弹（completionDismissed 生效）
    expect(input.value).toBe("~/projects/conductor");
    expect(screen.queryByRole("listbox")).toBeNull();
    expect((screen.getByRole("button", { name: /create/i }) as HTMLButtonElement).disabled).toBe(false);
  });
});

describe("S1 OPEN HISTORY 入口", () => {
  beforeEach(() => {
    useOpenSessionStore.setState({ open: true, tab: "history" });
  });

  it("没有 workdir 输入；列表最多 5 条并注明总数", async () => {
    renderModal();
    expect(screen.queryByLabelText("workdir")).toBeNull();
    await waitFor(() => expect(listSessions).toHaveBeenCalled());
    await waitFor(() => expect(screen.getAllByRole("button", { name: /^Delete session/ })).toHaveLength(5));
    expect(listSessions).toHaveBeenCalledWith(SERVER, { limit: 5 });
    expect(screen.getByText(/of 7 sessions/)).not.toBeNull();
  });

  it("搜索词防抖后以 q 参数发服务端请求", async () => {
    renderModal();
    await waitFor(() => expect(listSessions).toHaveBeenCalled());
    fireEvent.change(screen.getByLabelText("Search sessions"), { target: { value: "gif" } });
    await waitFor(() => expect(listSessions).toHaveBeenCalledWith(SERVER, { limit: 5, q: "gif" }));
  });

  it("行尾 ✕ = 服务端物理删除，成功后刷新列表", async () => {
    renderModal();
    await waitFor(() => expect(screen.getAllByRole("button", { name: /^Delete session/ })).toHaveLength(5));
    fireEvent.click(screen.getAllByRole("button", { name: /^Delete session/ })[0]);
    await waitFor(() => expect(deleteSession).toHaveBeenCalledWith(SERVER, "cs_0"));
    // 失效刷新后重新拉取（invalidate → refetch）
    await waitFor(() => expect(vi.mocked(listSessions).mock.calls.length).toBeGreaterThanOrEqual(2));
  });

  it("已打开的会话不再列出；拉取条数补足过滤量（limit = 5 + 已打开数）", async () => {
    useOpenedSessionsStore.setState({
      items: [{ serverId: SERVER.id, sid: "cs_0", openedAt: "2026-11-05T00:00:00.000Z" }],
    });
    renderModal();
    await waitFor(() => expect(listSessions).toHaveBeenCalledWith(SERVER, { limit: 6 }));
    await waitFor(() => expect(screen.getAllByRole("button", { name: /^Delete session/ })).toHaveLength(5));
    // cs_0 被过滤：第一条变成 cs_1；总数脚注仍按服务端 total（含已打开的）
    expect(screen.queryByText("会话 0 号")).toBeNull();
    expect(screen.getByText("会话 1 号")).not.toBeNull();
    expect(screen.getByText(/of 7 sessions/)).not.toBeNull();
  });

  it("搜索与已打开过滤叠加：q 照常上服务端，拉取条数仍补足", async () => {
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

  it("其他服务器的已打开条目不影响本服务器的历史列表", async () => {
    useOpenedSessionsStore.setState({
      items: [{ serverId: "srv_other", sid: "cs_0", openedAt: "2026-11-05T00:00:00.000Z" }],
    });
    renderModal();
    await waitFor(() => expect(listSessions).toHaveBeenCalledWith(SERVER, { limit: 5 }));
    await waitFor(() => expect(screen.getAllByRole("button", { name: /^Delete session/ })).toHaveLength(5));
    expect(screen.getByText("会话 0 号")).not.toBeNull();
  });

  it("全部会话都已打开 → 空态说明 all sessions are open", async () => {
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

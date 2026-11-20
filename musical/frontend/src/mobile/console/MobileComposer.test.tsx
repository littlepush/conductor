// MobileComposer 发送按钮与人工接管测试（2026-11-20 Issue #277）：
// - 运行中：空文本 STOP，有文本 QUEUE（与 web sendButtonState 同一口径），
//   清空回到 STOP；
// - ⏎ 提交（追加 turn / 入队），⇧⏎ 只换行不提交；
// - declared 人工文本等待接管：按钮槽变 INTERRUPT + SUBMIT，SUBMIT 空文本
//   禁用、有文本启用，提交走 human-input 端点，普通消息草稿冻结不被覆盖。

import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { appendTurn } from "../../lib/api/sessions";
import { submitHumanInput } from "../../lib/api/turns";
import type { Job, ServerEntry, SessionDetail, Turn } from "../../lib/api/types";
import type { SessionTimeline } from "../../features/console/timeline/model";
import { useTimelineStore } from "../../features/console/timeline/store";
import { useDraftStore } from "../../stores/draft";
import { MobileComposer } from "./MobileComposer";

vi.mock("../../lib/api/sessions", async () => {
  const actual = await vi.importActual("../../lib/api/sessions");
  return {
    ...actual,
    appendTurn: vi.fn().mockResolvedValue(undefined),
    createSession: vi.fn().mockResolvedValue({ session_id: "cs_new" }),
  };
});

vi.mock("../../lib/api/turns", async () => {
  const actual = await vi.importActual("../../lib/api/turns");
  return {
    ...actual,
    cancelTurn: vi.fn().mockResolvedValue(undefined),
    submitHumanInput: vi
      .fn()
      .mockResolvedValue({ job_id: "jb_1", status: "completed" }),
  };
});

vi.mock("../../lib/api/providers", async () => {
  const actual = await vi.importActual("../../lib/api/providers");
  return {
    ...actual,
    fetchMetadata: vi.fn().mockResolvedValue({ data: { providers: [] } }),
  };
});

vi.mock("../../lib/api/templates", async () => {
  const actual = await vi.importActual("../../lib/api/templates");
  return {
    ...actual,
    listTemplates: vi.fn().mockResolvedValue({ items: [] }),
  };
});

const SERVER: ServerEntry = {
  id: "srv_local",
  name: "local",
  baseUrl: "http://127.0.0.1:4099",
  auth: { type: "none" },
  createdAt: "2026-11-20T10:00:00",
};

const SESSION = {
  session_id: "cs_1",
  title: "会话",
  active_turn: { turn_id: "tn_1" },
} as unknown as SessionDetail;

/** 种一条在途 turn 的时间线（在途判定走 timeline store，与生产同口径）。 */
function seedRunningTimeline(jobs: Job[] = []): void {
  const turn = {
    turn_id: "tn_1",
    session_id: "cs_1",
    status: "running",
  } as unknown as Turn;
  const timeline: SessionTimeline = {
    turns: {
      tn_1: {
        turn,
        jobs,
        messages: [],
        toolCalls: [],
        live: {},
        humanRequestId: null,
        humanRequests: [],
        usage: [],
        artifacts: null,
        transitions: null,
        collapsed: false,
      },
    },
    order: ["tn_1"],
    queue: [],
  };
  useTimelineStore.setState({ sessions: { "srv_local/cs_1": timeline } });
}

/** declared 人工文本等待的 waiting job（form = input：options 为空）。 */
function makeWaitingJob(): Job {
  return {
    job_id: "jb_1",
    turn_id: "tn_1",
    session_id: "cs_1",
    status: "waiting_human",
    wait_kind: "declared",
    waiting_request: { kind: "input", title: "", description: "", options: [] },
  } as unknown as Job;
}

function renderComposer() {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(
    <MemoryRouter>
      <QueryClientProvider client={client}>
        <MobileComposer server={SERVER} session={SESSION} draftKey="cs_1" />
      </QueryClientProvider>
    </MemoryRouter>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  useTimelineStore.setState({ sessions: {} });
  useDraftStore.getState().updateDraft("cs_1", { text: "", attachments: [] });
});

describe("MobileComposer 发送按钮（Issue #277 第 1 项）", () => {
  it("运行中空文本显示 STOP、无 QUEUE", () => {
    seedRunningTimeline();
    renderComposer();
    expect(screen.getByText("■ STOP")).toBeTruthy();
    expect(screen.queryByText("QUEUE")).toBeNull();
  });

  it("运行中输入文字切换为 QUEUE，清空回到 STOP", () => {
    seedRunningTimeline();
    renderComposer();
    const textarea = screen.getByPlaceholderText("Type a message…");
    fireEvent.change(textarea, { target: { value: "hello" } });
    expect(screen.getByText("QUEUE")).toBeTruthy();
    expect(screen.queryByText("■ STOP")).toBeNull();
    fireEvent.change(textarea, { target: { value: "" } });
    expect(screen.getByText("■ STOP")).toBeTruthy();
  });

  it("⏎ 提交追加 turn，⇧⏎ 只换行不提交", async () => {
    seedRunningTimeline();
    renderComposer();
    const textarea = screen.getByPlaceholderText("Type a message…");
    fireEvent.change(textarea, { target: { value: "queued message" } });
    fireEvent.keyDown(textarea, { key: "Enter", shiftKey: true });
    expect(appendTurn).not.toHaveBeenCalled();
    fireEvent.keyDown(textarea, { key: "Enter" });
    await waitFor(() => expect(appendTurn).toHaveBeenCalledTimes(1));
    // 提交后草稿清空，按钮回到 STOP
    expect(useDraftStore.getState().drafts["cs_1"]?.text).toBe("");
  });
});

describe("MobileComposer declared 人工文本接管（Issue #277 第 2 项）", () => {
  it("等待期间按钮槽变 INTERRUPT + SUBMIT，SUBMIT 随文本启停", () => {
    seedRunningTimeline([makeWaitingJob()]);
    useDraftStore.getState().updateDraft("cs_1", { text: "普通草稿" });
    renderComposer();
    expect(screen.getByText("INTERRUPT")).toBeTruthy();
    const submit = screen.getByText("SUBMIT") as HTMLButtonElement;
    expect(submit.disabled).toBe(true);
    fireEvent.change(screen.getByPlaceholderText(/Type your input/), {
      target: { value: "人工应答" },
    });
    expect((screen.getByText("SUBMIT") as HTMLButtonElement).disabled).toBe(false);
    // 接管输入不污染普通消息草稿
    expect(useDraftStore.getState().drafts["cs_1"]?.text).toBe("普通草稿");
  });

  it("SUBMIT 提交走 human-input 端点", async () => {
    seedRunningTimeline([makeWaitingJob()]);
    renderComposer();
    fireEvent.change(screen.getByPlaceholderText(/Type your input/), {
      target: { value: "  人工应答  " },
    });
    fireEvent.click(screen.getByText("SUBMIT"));
    await waitFor(() => expect(submitHumanInput).toHaveBeenCalledTimes(1));
    expect(submitHumanInput).toHaveBeenCalledWith(
      SERVER,
      "cs_1",
      "tn_1",
      { text: "人工应答" },
    );
    // 人工应答不进普通消息通道
    expect(appendTurn).not.toHaveBeenCalled();
  });
});

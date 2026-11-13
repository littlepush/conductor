// Issue #114 回归测试：空白草稿页「上次选择」回填的弹回循环。
// 记忆只剩 template 非空（provider 随模板缺省的创建形态）时，用户把 TEMPLATE
// 选回 none 会让草稿回到五框全空、回填门槛重新满足——修复前 effect 会把记忆
// 里的模板写回去，none 永远选不上；修复后同一挂载期内只回填一次，none 保持。
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { MemoryRouter } from "react-router";

import type { MetadataProviderEntry, ServerEntry, SessionDetail, Template } from "../../lib/api/types";
import type { Draft } from "../../stores/draft";
import type { SessionTimeline } from "./timeline/model";
import { useTimelineStore } from "./timeline/store";
import { DRAFT_KEY_BLANK, useDraftStore } from "../../stores/draft";
import { Composer } from "./Composer";

const getLastSelectedMock = vi.fn();
const listTemplatesMock = vi.fn();
const fetchMetadataMock = vi.fn();

vi.mock("../../lib/api/lastSelected", () => ({
  getLastSelected: (...args: unknown[]) => getLastSelectedMock(...args),
}));
vi.mock("../../lib/api/templates", () => ({
  listTemplates: (...args: unknown[]) => listTemplatesMock(...args),
}));
vi.mock("../../lib/api/providers", () => ({
  fetchMetadata: (...args: unknown[]) => fetchMetadataMock(...args),
}));
vi.mock("../../lib/api/sessions", () => ({
  createSession: vi.fn(),
  appendTurn: vi.fn(),
}));
vi.mock("../../lib/api/turns", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../../lib/api/turns")>();
  return {
    ...actual,
    cancelTurn: vi.fn(),
    submitHumanInput: (...args: unknown[]) => submitHumanInputMock(...args),
  };
});
const submitHumanInputMock = vi.fn();
vi.mock("../../lib/api/uploads", () => ({ uploadFiles: vi.fn() }));
vi.mock("../../lib/fixture", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../../lib/fixture")>();
  return { ...actual, useFixture: () => ({ kind: "off" }) };
});

const SERVER = {
  id: "srv_a",
  name: "local",
  baseUrl: "http://127.0.0.1:4099",
  auth: { kind: "none" },
  createdAt: "2026-11-11T00:00:00Z",
} as unknown as ServerEntry;

const PROVIDERS = [
  {
    provider: "zcode",
    ok: true,
    agents: [],
    thought_levels: [],
    models: [],
  },
] as unknown as MetadataProviderEntry[];

const TEMPLATES = [
  { name: "Archetector", body: {}, created_at: "", updated_at: "", warnings: [] },
] as unknown as Template[];

const TEMPLATE_ONLY_MEMORY = {
  provider: null,
  agent: null,
  thought_level: null,
  model: null,
  template: "Archetector",
  updated_at: "2026-11-10T16:42:44.813Z",
};

const NO_MEMORY = {
  provider: null,
  agent: null,
  thought_level: null,
  model: null,
  template: null,
  updated_at: null,
};

function renderComposer(session: SessionDetail | null = null, draftKey = DRAFT_KEY_BLANK) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={["/"]}>
        <Composer server={SERVER} session={session} draftKey={draftKey} />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

/** 构造带 declared 等待 job 的时间线（接管判定只消费这些字段）。 */
function waitingTimeline(
  jobId: string,
  form: { kind: string; options: string[] },
): SessionTimeline {
  return {
    turns: {
      tn_wait: {
        turn: {
          turn_id: "tn_wait",
          session_id: "cs_1",
          provider: "zcode",
          status: "running",
          created_at: "2026-11-14T10:00:00",
          template_name: "dev-pipeline",
          wait_kind: "declared",
          waiting_request: null,
        },
        jobs: [
          {
            job_id: jobId,
            turn_id: "tn_wait",
            session_id: "cs_1",
            kind: "step",
            step_id: "human_review",
            status: "waiting_human",
            wait_kind: "declared",
            waiting_request: {
              kind: form.kind,
              title: "请写下下一步指示",
              description: "",
              options: form.options,
            },
          },
        ],
      },
    },
    order: ["tn_wait"],
    queue: [],
  } as unknown as SessionTimeline;
}

const SESSION = {
  session_id: "cs_1",
} as unknown as SessionDetail;

/** 排队消息草稿（接管期间应被冻结不动）。 */
function queuedDraft(text: string, withAttachment = false): Draft {
  return {
    text,
    attachments: withAttachment
      ? [{ name: "a.png", uri: "file://a.png", size: 1024 }]
      : [],
    provider: null,
    agent: null,
    thoughtLevel: null,
    template: null,
    model: null,
    workdir: "",
    updatedAt: 1,
  };
}

function templateTrigger(): HTMLElement {
  // TEMPLATE 是 composer 五下拉的第一个（Select 触发器为 role=combobox）
  return screen.getAllByRole("combobox")[0];
}

beforeEach(() => {
  useDraftStore.setState({ drafts: {} });
  useTimelineStore.setState({ sessions: {} });
  submitHumanInputMock.mockReset();
  submitHumanInputMock.mockResolvedValue({ job_id: "jb_wait", status: "completed" });
  getLastSelectedMock.mockReset();
  listTemplatesMock.mockReset();
  fetchMetadataMock.mockReset();
  listTemplatesMock.mockResolvedValue({ items: TEMPLATES });
  fetchMetadataMock.mockResolvedValue({ data: { providers: PROVIDERS } });
});

describe("空白草稿「上次选择」回填一次性开关（Issue #114）", () => {
  it("记忆只剩 template 非空时回填 TEMPLATE（既有功能不变）", async () => {
    getLastSelectedMock.mockResolvedValue(TEMPLATE_ONLY_MEMORY);
    renderComposer();
    await waitFor(() => {
      expect(templateTrigger().textContent).toContain("Archetector");
    });
  });

  it("选 none 后保持 none，不再被记忆写回（弹回循环回归）", async () => {
    getLastSelectedMock.mockResolvedValue(TEMPLATE_ONLY_MEMORY);
    renderComposer();
    await waitFor(() => {
      expect(templateTrigger().textContent).toContain("Archetector");
    });

    fireEvent.click(templateTrigger());
    const noneOption = await screen.findByRole("option", { name: "none" });
    fireEvent.click(noneOption);
    expect(templateTrigger().textContent).toContain("none");

    // 放跑若干轮渲染：修复前回填 effect 在此期间把记忆写回，值弹回 Archetector
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 120));
    });
    expect(templateTrigger().textContent).toContain("none");
    expect(templateTrigger().textContent).not.toContain("Archetector");
    // 草稿里 template 确实是 null（发送参数按单一模式走）
    expect(useDraftStore.getState().drafts[DRAFT_KEY_BLANK]?.template).toBeNull();
  });

  it("无记忆（全空记录）不回填，TEMPLATE 维持 none", async () => {
    getLastSelectedMock.mockResolvedValue(NO_MEMORY);
    renderComposer();
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 120));
    });
    expect(templateTrigger().textContent).toContain("none");
    expect(templateTrigger().textContent).not.toContain("Archetector");
    expect(useDraftStore.getState().drafts[DRAFT_KEY_BLANK]?.template ?? null).toBeNull();
  });
});

describe("declared · input 形态接管（Issue #204）", () => {
  it("等待出现：五下拉禁用、附件按钮隐藏、输入盒切应答文本、按钮槽变 INTERRUPT+SUBMIT", () => {
    // 草稿里预置排队消息（应被冻结不动）与附件
    useDraftStore.setState({ drafts: { cs_1: queuedDraft("排队中的消息", true) } });
    useTimelineStore.setState({
      sessions: { "srv_a/cs_1": waitingTimeline("jb_wait", { kind: "input", options: [] }) },
    });
    renderComposer(SESSION, "cs_1");

    // 接管文案与按钮（contenteditable 的占位文案在 data-placeholder 属性上）
    const editor = document.querySelector("[data-composer-input]") as HTMLElement;
    expect(editor.getAttribute("data-placeholder")).toBe("Type your input… ⏎ submit · ⇧⏎ newline");
    expect(screen.getByRole("button", { name: "INTERRUPT" })).toBeTruthy();
    const submit = screen.getByRole("button", { name: "SUBMIT" }) as HTMLButtonElement;
    expect(submit.disabled).toBe(true); // 空文本禁用
    // 五下拉全部禁用（值保留）
    for (const box of screen.getAllByRole("combobox")) {
      expect((box as HTMLElement).getAttribute("aria-disabled")).toBe("true");
    }
    // 附件按钮 / 麦克风隐藏（麦克风在 jsdom 可能因能力缺失本就不渲染，附件按钮是断言重点）
    expect(screen.queryByRole("button", { name: "Attach files" })).toBeNull();
  });

  it("输入写本地应答状态（草稿文本不动），SUBMIT 提交 {text} 到等待 turn", async () => {
    useTimelineStore.setState({
      sessions: { "srv_a/cs_1": waitingTimeline("jb_wait", { kind: "input", options: [] }) },
    });
    useDraftStore.setState({ drafts: { cs_1: queuedDraft("排队中的消息") } });
    renderComposer(SESSION, "cs_1");

    const editor = document.querySelector("[data-composer-input]") as HTMLElement;
    expect(editor).not.toBeNull();
    fireEvent.input(editor, { target: { textContent: "下一步先补限流测试" } });
    const submit = screen.getByRole("button", { name: "SUBMIT" }) as HTMLButtonElement;
    await waitFor(() => {
      expect(submit.disabled).toBe(false);
    });
    fireEvent.click(submit);
    await waitFor(() => {
      expect(submitHumanInputMock).toHaveBeenCalledWith(
        expect.objectContaining({ id: "srv_a" }),
        "cs_1",
        "tn_wait",
        { text: "下一步先补限流测试" },
    );
    });
    // 草稿冻结：排队消息文本不被应答覆盖
    const draft = useDraftStore.getState().drafts["cs_1"];
    expect(draft?.text).toBe("排队中的消息");
  });

  it("verdict 形态（enum 步骤）不接管：主输入区保持正常发送形态", () => {
    useTimelineStore.setState({
      sessions: {
        "srv_a/cs_1": waitingTimeline("jb_wait", {
          kind: "verdict",
          options: ["通过", "需修改"],
        }),
      },
    });
    renderComposer(SESSION, "cs_1");
    expect(screen.queryByRole("button", { name: "INTERRUPT" })).toBeNull();
    expect(screen.queryByRole("button", { name: "SUBMIT" })).toBeNull();
    const editor = document.querySelector("[data-composer-input]") as HTMLElement;
    expect(editor.getAttribute("data-placeholder")).not.toBe(
      "Type your input… ⏎ submit · ⇧⏎ newline",
    );
  });

  it("等待解除（job 帧翻转）：接管撤除，恢复排队消息输入形态", async () => {
    useTimelineStore.setState({
      sessions: { "srv_a/cs_1": waitingTimeline("jb_wait", { kind: "input", options: [] }) },
    });
    renderComposer(SESSION, "cs_1");
    expect(screen.getByRole("button", { name: "SUBMIT" })).toBeTruthy();

    // job 完成 → 等待消失（时间线只剩终态 turn）
    act(() => {
      useTimelineStore.setState({
        sessions: {
          "srv_a/cs_1": {
            turns: {
              tn_wait: {
                turn: { turn_id: "tn_wait", status: "completed" },
                jobs: [],
              },
            },
            order: ["tn_wait"],
            queue: [],
          } as unknown as SessionTimeline,
        },
      });
    });
    expect(screen.queryByRole("button", { name: "SUBMIT" })).toBeNull();
    expect(screen.queryByRole("button", { name: "INTERRUPT" })).toBeNull();
  });
});

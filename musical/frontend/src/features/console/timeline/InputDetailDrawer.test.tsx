// InputDetailDrawer 的组件测试：数据驱动的抽屉状态（记录平铺 / legacy 历史视图 /
// 未就绪 / 拉取失败 Retry / 分页 / OVERVIEW 页签 / 修订号增量续读）。
// listExecutionRecords 以 vi.mock 打桩——抽屉只按契约消费分页形状。

import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { ExecutionRecordsPage, Job, ServerEntry } from "../../../lib/api/types";
import { InputDetailDrawer } from "./InputDetailDrawer";

const listExecutionRecords = vi.hoisted(() => vi.fn());

vi.mock("../../../lib/api/turns", async (importOriginal) => {
  const original = await importOriginal<typeof import("../../../lib/api/turns")>();
  return {
    ...original,
    listExecutionRecords: listExecutionRecords,
  };
});

function makeJob(overrides: Partial<Job> = {}): Job {
  return {
    job_id: "jb_1",
    turn_id: "tn_1",
    session_id: "cs_1",
    kind: "step",
    step_id: "design",
    iteration: 1,
    seq: 1,
    provider: "kimi",
    agent: null,
    conversation: "design",
    status: "completed",
    exit_code: 0,
    error_code: null,
    error_message: null,
    output: null,
    usage: null,
    format_retry_count: null,
    duration_ms: 1000,
    started_at: "2026-11-14T10:00:00",
    finished_at: "2026-11-14T10:00:01",
    created_at: "2026-11-14T10:00:00",
    wait_kind: null,
    waiting_request: null,
    inputs: null,
    attempt_no: 1,
    previous_job_id: null,
    step_type: "agent",
    execution_revision: 3,
    input_availability: "recorded",
    execution_summary: {
      type: "agent",
      availability: "recorded",
      latest_prompt_record_index: 3,
      prompt_state: "dispatch_attempted",
      repair_count: 1,
      input_count: 2,
    },
    ...overrides,
  };
}

function page(overrides: Partial<ExecutionRecordsPage> = {}): ExecutionRecordsPage {
  return {
    items: [],
    next_after: 0,
    has_more: false,
    revision: 0,
    legacy: null,
    ...overrides,
  };
}

const server = {
  id: "srv1",
  name: "local",
  baseUrl: "http://127.0.0.1:4099",
  auth: null,
  createdAt: "2026-11-15T00:00:00",
} as unknown as ServerEntry;

function renderDrawer(job: Job): void {
  render(<InputDetailDrawer job={job} server={server} sessionId="cs_1" turnId="tn_1" onClose={() => {}} />);
}

beforeEach(() => {
  listExecutionRecords.mockReset();
});

describe("InputDetailDrawer 记录平铺（agent）", () => {
  it("prepared 与 dispatch_attempted 记录按序平铺，修复序号按 purpose 计数", async () => {
    listExecutionRecords.mockResolvedValue(
      page({
        items: [
          {
            job_id: "jb_1",
            record_index: 1,
            record_type: "prompt_prepared",
            created_at: "2026-11-14T10:00:00",
            payload: { purpose: "initial", blocks: [{ type: "text", text: "first prompt" }], redactions: [] },
          },
          {
            job_id: "jb_1",
            record_index: 2,
            record_type: "prompt_dispatch_attempted",
            created_at: "2026-11-14T10:00:05",
            payload: { prepared_record_index: 1 },
          },
          {
            job_id: "jb_1",
            record_index: 3,
            record_type: "prompt_prepared",
            created_at: "2026-11-14T10:00:10",
            payload: { purpose: "format_retry", blocks: [{ type: "text", text: "repaired prompt" }], redactions: [] },
          },
          {
            job_id: "jb_1",
            record_index: 4,
            record_type: "prompt_dispatch_attempted",
            created_at: "2026-11-14T10:00:15",
            payload: { prepared_record_index: 3 },
          },
        ],
        next_after: 4,
        has_more: false,
        revision: 4,
      }),
    );
    renderDrawer(makeJob());
    await waitFor(() => { expect(screen.getByText("first prompt")).toBeTruthy(); });
    expect(screen.getByText("Initial input")).toBeTruthy();
    // 初次发送不带修复序号；修复发送按 prepared_record_index 关联序号
    expect(screen.getByText("◆ Dispatch attempted")).toBeTruthy();
    expect(screen.getByText("◆ Dispatch attempted · repair 1 of 1")).toBeTruthy();
    expect(screen.getByText("Repair 1")).toBeTruthy();
    expect(screen.getByText("repaired prompt")).toBeTruthy();
  });

  it("has_more 时给出 Load more 并在点击后翻页追加（record_index 去重）", async () => {
    // 首页按接口上限填满 50 条（revision = 最大索引 50），has_more 指向 51；
    // job.execution_revision 与首页一致：不触发自动链式补读
    const localJob = makeJob({ execution_revision: 50 });
    const firstPageItems = Array.from({ length: 50 }, (_, i) => ({
      job_id: "jb_1",
      record_index: i + 1,
      record_type: "prompt_prepared",
      created_at: "2026-11-14T10:00:00",
      payload: { purpose: "initial", blocks: [{ type: "text", text: `record ${i + 1}` }], redactions: [] },
    }));
    // revision 与 has_more 同快照：快照里有第 51 条 → revision 至少 51
    listExecutionRecords.mockResolvedValueOnce(
      page({ items: firstPageItems, next_after: 50, has_more: true, revision: 51 }),
    );
    renderDrawer(localJob);
    // 等首页渲染出现 Load more，再为翻页准备第二页的桩
    await waitFor(() => { expect(screen.getByText("Load more")).toBeTruthy(); });
    listExecutionRecords.mockResolvedValueOnce(
      page({
        items: [
          {
            job_id: "jb_1",
            record_index: 51,
            record_type: "prompt_prepared",
            created_at: "2026-11-14T10:00:20",
            payload: { purpose: "format_retry", blocks: [{ type: "text", text: "page two" }], redactions: [] },
          },
        ],
        next_after: 51,
        has_more: false,
        revision: 51,
      }),
    );
    fireEvent.click(screen.getByText("Load more"));
    await waitFor(() => { expect(screen.getByText("page two")).toBeTruthy(); });
    // 首页的重复记录不重复渲染
    expect(screen.getAllByText("record 1")).toHaveLength(1);
    expect(screen.queryByText("Load more")).toBeNull();
  });

  it("拉取失败：Could not load input. + Retry 重拉成功", async () => {
    listExecutionRecords.mockRejectedValueOnce(new Error("network down"));
    renderDrawer(makeJob({ execution_revision: 1 }));
    await waitFor(() => { expect(screen.getByText("Could not load input.")).toBeTruthy(); });
    listExecutionRecords.mockResolvedValueOnce(
      page({
        items: [
          {
            job_id: "jb_1",
            record_index: 1,
            record_type: "prompt_prepared",
            created_at: "2026-11-14T10:00:00",
            payload: { purpose: "initial", blocks: [{ type: "text", text: "recovered" }], redactions: [] },
          },
        ],
        next_after: 1,
        has_more: false,
        revision: 1,
      }),
    );
    fireEvent.click(screen.getByText("Retry"));
    await waitFor(() => { expect(screen.getByText("recovered")).toBeTruthy(); });
  });

  it("无记录且 job 未到终态：输入未就绪", async () => {
    listExecutionRecords.mockResolvedValue(page({ revision: 0 }));
    renderDrawer(makeJob({ status: "running", input_availability: "unavailable", execution_revision: 0 }));
    expect(await screen.findByText("Input is not ready.")).toBeTruthy();
    expect(
      screen.getByText("The prompt appears here once the step dispatches."),
    ).toBeTruthy();
  });

  it("无记录且已终态：Input was not recorded.", async () => {
    listExecutionRecords.mockResolvedValue(page({ revision: 0 }));
    renderDrawer(makeJob({ status: "completed", input_availability: "unavailable", execution_revision: 0 }));
    expect(await screen.findByText("Input was not recorded.")).toBeTruthy();
  });

  it("旧数据走 legacy 历史输入视图（初次 prompt + hint 纠正）", async () => {
    listExecutionRecords.mockResolvedValue(
      page({
        revision: 0,
        legacy: {
          source: "job_columns",
          initial_prompt: { blocks: [{ type: "text", text: "old prompt" }], redactions: [] },
          corrections: [{ ordinal: 1, text: "must be JSON", completeness: "hint_only", redactions: [] }],
        },
      }),
    );
    renderDrawer(makeJob({ input_availability: "legacy", execution_revision: 0, execution_summary: { type: "agent", availability: "legacy", latest_prompt_record_index: null, prompt_state: "legacy", repair_count: 1, input_count: null } }));
    expect(await screen.findByText("old prompt")).toBeTruthy();
    expect(screen.getByText("Corrections")).toBeTruthy();
    expect(screen.getByText(/1 · must be JSON/)).toBeTruthy();
  });
});

describe("InputDetailDrawer 其他类型与页签", () => {
  it("human：提问与回答（outcome 驱动）", async () => {
    listExecutionRecords.mockResolvedValue(page({ revision: 0 }));
    renderDrawer(
      makeJob({
        step_type: "human",
        execution_revision: 0,
        status: "completed",
        execution_summary: {
          type: "human",
          availability: "recorded",
          request_record_index: 1,
          phase: "choice",
          request_preview: "请确认发布方式",
          request_preview_truncated: false,
          answer_source: "user",
          answer_preview: "通过",
          answer_preview_truncated: false,
          outcome: "answered",
        },
      }),
    );
    await waitFor(() => { expect(screen.getByText("请确认发布方式")).toBeTruthy(); });
    expect(screen.getByText("通过")).toBeTruthy();
  });

  it("loop_count_detector：结果行", async () => {
    listExecutionRecords.mockResolvedValue(
      page({
        revision: 1,
        items: [
          {
            job_id: "jb_1",
            record_index: 1,
            record_type: "builtin_completed",
            created_at: "2026-11-14T10:00:00",
            payload: { inputs: [{ watch: "review", limit: 3 }], output: { count: 3, limit: 3, reached: true } },
          },
        ],
      }),
    );
    renderDrawer(makeJob({ step_type: "loop_count_detector", execution_summary: { type: "loop_count_detector", availability: "recorded", watch: "review", limit: 3, count: 3, reached: true } }));
    await waitFor(() => { expect(screen.getByText(/reached: true/)).toBeTruthy(); });
    expect(screen.getByText(/count: 3/)).toBeTruthy();
    expect(screen.getByText(/limit: 3/)).toBeTruthy();
  });

  it("OVERVIEW 页签：类型事实", async () => {
    listExecutionRecords.mockResolvedValue(page({ revision: 0 }));
    renderDrawer(makeJob({ execution_revision: 0 }));
    fireEvent.click(screen.getByText("OVERVIEW"));
    expect(screen.getByText(/Type: agent/)).toBeTruthy();
    expect(screen.getByText("Prompt state: dispatch_attempted")).toBeTruthy();
    expect(screen.getByText("Inputs present: 2")).toBeTruthy();
  });

  it("抽屉标题：formatter 用 job_id，普通步骤用 a{尝试序号}", async () => {
    listExecutionRecords.mockResolvedValue(page({ revision: 0 }));
    const { unmount } = render(
      <InputDetailDrawer job={makeJob({ kind: "formatter", step_id: "review", job_id: "jb_fmt1", attempt_no: null, step_type: null, execution_revision: 0 })} server={server} sessionId="cs_1" turnId="tn_1" onClose={() => {}} />,
    );
    expect(screen.getByRole("dialog", { name: "Input detail · Formatter · review · jb_fmt1" })).toBeTruthy();
    unmount();
    render(<InputDetailDrawer job={makeJob({ job_id: "jb_2", attempt_no: 2 })} server={server} sessionId="cs_1" turnId="tn_1" onClose={() => {}} />);
    expect(screen.getByRole("dialog", { name: "Input detail · Agent · design · a2" })).toBeTruthy();
  });

  it("关闭按钮触发 onClose", async () => {
    listExecutionRecords.mockResolvedValue(page({ revision: 0 }));
    const onClose = vi.fn();
    render(<InputDetailDrawer job={makeJob()} server={server} sessionId="cs_1" turnId="tn_1" onClose={onClose} />);
    fireEvent.click(screen.getByRole("button", { name: "Close" }));
    expect(onClose).toHaveBeenCalledTimes(1);
  });
});

describe("InputDetailDrawer 记录正文细节（执行时记录口径）", () => {
  it("prompt 块按原文渲染：首尾空白保留，非文本块给类型占位行", async () => {
    listExecutionRecords.mockResolvedValue(
      page({
        revision: 1,
        items: [
          {
            job_id: "jb_1",
            record_index: 1,
            record_type: "prompt_prepared",
            created_at: "2026-11-14T10:00:00",
            payload: {
              purpose: "initial",
              blocks: [
                { type: "text", text: "  keeps leading and trailing spaces  " },
                { type: "image", name: "screenshot" },
              ],
              redactions: [],
            },
          },
        ],
      }),
    );
    renderDrawer(makeJob());
    await waitFor(() => {
      expect(screen.getByText(/keeps leading and trailing spaces/)).toBeTruthy();
    });
    expect(screen.getByText(/\[block · image · screenshot\]/)).toBeTruthy();
  });

  it("human_requested：选项与输入快照一起显示", async () => {
    listExecutionRecords.mockResolvedValue(
      page({
        revision: 1,
        items: [
          {
            job_id: "jb_1",
            record_index: 1,
            record_type: "human_requested",
            created_at: "2026-11-14T10:00:00",
            payload: {
              phase: "choice",
              title: "请确认数据库类型",
              options: ["PostgreSQL", "MySQL"],
              inputs: [
                { name: "db_type", present: false, prompt_title: "Database type" },
                { name: "migration_plan", present: true },
              ],
            },
          },
        ],
      }),
    );
    renderDrawer(makeJob({ step_type: "human" }));
    await waitFor(() => { expect(screen.getByText(/请确认数据库类型/)).toBeTruthy(); });
    expect(screen.getByText(/options: PostgreSQL \/ MySQL/)).toBeTruthy();
    expect(screen.getByText(/input · Database type · source: db_type · missing/)).toBeTruthy();
    expect(screen.getByText(/input · migration_plan · present/)).toBeTruthy();
  });

  it("builtin_completed：输入与输出都显示", async () => {
    listExecutionRecords.mockResolvedValue(
      page({
        revision: 1,
        items: [
          {
            job_id: "jb_1",
            record_index: 1,
            record_type: "builtin_completed",
            created_at: "2026-11-14T10:00:00",
            payload: {
              inputs: [{ watch: "archer", limit: 3, round_base: 0 }],
              output: { count: 2, limit: 3, reached: false },
            },
          },
        ],
      }),
    );
    renderDrawer(makeJob({ step_type: "loop_count_detector" }));
    await waitFor(() => { expect(screen.getByText(/input · watch: archer/)).toBeTruthy(); });
    expect(screen.getByText(/input · limit: 3/)).toBeTruthy();
    expect(screen.getByText(/input · round_base: 0/)).toBeTruthy();
    expect(screen.getByText(/count: 2/)).toBeTruthy();
    expect(screen.getByText(/reached: false/)).toBeTruthy();
  });

  it("dispatch 标题按 prepared_record_index 关联：初次发送无修复序号", async () => {
    listExecutionRecords.mockResolvedValue(
      page({
        revision: 2,
        items: [
          {
            job_id: "jb_1",
            record_index: 1,
            record_type: "prompt_prepared",
            created_at: "2026-11-14T10:00:00",
            payload: { purpose: "initial", blocks: [{ type: "text", text: "first" }], redactions: [] },
          },
          {
            job_id: "jb_1",
            record_index: 2,
            record_type: "prompt_dispatch_attempted",
            created_at: "2026-11-14T10:00:01",
            payload: { prepared_record_index: 1 },
          },
        ],
      }),
    );
    renderDrawer(makeJob());
    await waitFor(() => { expect(screen.getByText("◆ Dispatch attempted")).toBeTruthy(); });
  });
});

describe("InputDetailDrawer 增量链式补读", () => {
  it("首页落定后按 job 修订号补读新增记录（首页在拉取中时修订已变大）", async () => {
    listExecutionRecords
      .mockResolvedValueOnce(
        page({
          items: [
            {
              job_id: "jb_1",
              record_index: 1,
              record_type: "prompt_prepared",
              created_at: "2026-11-14T10:00:00",
              payload: { purpose: "initial", blocks: [{ type: "text", text: "record one" }], redactions: [] },
            },
          ],
          next_after: 1,
          has_more: false,
          revision: 1,
        }),
      )
      .mockResolvedValueOnce(
        page({
          items: [
            {
              job_id: "jb_1",
              record_index: 2,
              record_type: "prompt_prepared",
              created_at: "2026-11-14T10:00:10",
              payload: { purpose: "initial", blocks: [{ type: "text", text: "record two" }], redactions: [] },
            },
            {
              job_id: "jb_1",
              record_index: 3,
              record_type: "prompt_prepared",
              created_at: "2026-11-14T10:00:20",
              payload: { purpose: "initial", blocks: [{ type: "text", text: "record three" }], redactions: [] },
            },
          ],
          next_after: 3,
          has_more: false,
          revision: 3,
        }),
      );
    // job.execution_revision = 3：首页（revision 1）落定后自动补读新记录
    renderDrawer(makeJob({ execution_revision: 3 }));
    await waitFor(() => { expect(screen.getByText("record three")).toBeTruthy(); });
    expect(screen.getByText("record one")).toBeTruthy();
    expect(screen.getByText("record two")).toBeTruthy();
  });

  it("追加分页失败：提示错误并可重试", async () => {
    // 首页按接口上限填满 50 条（revision = 最大索引 50），has_more 指向 51；
    // job.execution_revision 与首页一致：不触发自动链式补读
    const localJob = makeJob({ execution_revision: 50 });
    const firstPageItems = Array.from({ length: 50 }, (_, i) => ({
      job_id: "jb_1",
      record_index: i + 1,
      record_type: "prompt_prepared",
      created_at: "2026-11-14T10:00:00",
      payload: { purpose: "initial", blocks: [{ type: "text", text: `record ${i + 1}` }], redactions: [] },
    }));
    // revision 与 has_more 同快照：快照里有第 51 条 → revision 至少 51
    listExecutionRecords
      .mockResolvedValueOnce(page({ items: firstPageItems, next_after: 50, has_more: true, revision: 51 }));
    renderDrawer(localJob);
    await waitFor(() => { expect(screen.getByText("Load more")).toBeTruthy(); });
    listExecutionRecords.mockRejectedValueOnce(new Error("network down"));
    fireEvent.click(screen.getByText("Load more"));
    await waitFor(() => { expect(screen.getByText("Could not load the next page.")).toBeTruthy(); });
    // 追加失败后 Retry 顶替 Load more（同一请求不重复给两个按钮）
    expect(screen.queryByText("Load more")).toBeNull();
    expect(screen.getByText("record 1")).toBeTruthy();
    listExecutionRecords.mockResolvedValueOnce(
      page({
        items: [
          {
            job_id: "jb_1",
            record_index: 51,
            record_type: "prompt_prepared",
            created_at: "2026-11-14T10:00:20",
            payload: { purpose: "format_retry", blocks: [{ type: "text", text: "page two" }], redactions: [] },
          },
        ],
        next_after: 51,
        has_more: false,
        revision: 51,
      }),
    );
    fireEvent.click(screen.getByText("Retry"));
    await waitFor(() => { expect(screen.getByText("page two")).toBeTruthy(); });
    expect(screen.queryByText("Could not load the next page.")).toBeNull();
  });
});

describe("InputDetailDrawer 关闭与焦点", () => {
  it("closes when the backdrop is clicked but stays open when the drawer is clicked", async () => {
    listExecutionRecords.mockResolvedValue(page({ revision: 0 }));
    const onClose = vi.fn();
    render(<InputDetailDrawer job={makeJob()} server={server} sessionId="cs_1" turnId="tn_1" onClose={onClose} />);
    const dialog = await screen.findByRole("dialog");
    const backdrop = dialog.parentElement;
    expect(backdrop).not.toBeNull();

    fireEvent.click(dialog);
    expect(onClose).not.toHaveBeenCalled();

    fireEvent.click(backdrop!);
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it("Esc 关闭抽屉并把焦点还给打开前的元素", async () => {
    listExecutionRecords.mockResolvedValue(page({ revision: 0 }));
    const onClose = vi.fn();
    const opener = document.createElement("button");
    opener.textContent = "opener";
    document.body.appendChild(opener);
    opener.focus();
    render(<InputDetailDrawer job={makeJob()} server={server} sessionId="cs_1" turnId="tn_1" onClose={onClose} />);
    await waitFor(() => { expect(screen.getByRole("dialog")).toBeTruthy(); });
    expect(document.activeElement).toBe(screen.getByRole("button", { name: "Close" }));
    fireEvent.keyDown(document, { key: "Escape" });
    expect(onClose).toHaveBeenCalledTimes(1);
    document.body.removeChild(opener);
  });
});

describe("InputDetailDrawer execution_revision 增量更新", () => {
  it("job 帧更新 execution_revision 后增量补读（after=本地最大索引，去重合并）", async () => {
    const baseJob = makeJob({ execution_revision: 1 });
    listExecutionRecords.mockResolvedValueOnce(
      page({
        items: [
          {
            job_id: "jb_1",
            record_index: 1,
            record_type: "prompt_prepared",
            created_at: "2026-11-14T10:00:00",
            payload: { purpose: "initial", blocks: [{ type: "text", text: "record one" }], redactions: [] },
          },
        ],
        next_after: 1,
        has_more: false,
        revision: 3,
      }),
    );
    const { rerender } = render(
      <InputDetailDrawer job={baseJob} server={server} sessionId="cs_1" turnId="tn_1" onClose={() => {}} />,
    );
    await waitFor(() => { expect(screen.getByText("record one")).toBeTruthy(); });
    // job 帧到达：execution_revision 3 → 5（对象随 entry.jobs 更新）
    const updatedJob = { ...baseJob, execution_revision: 5 };
    listExecutionRecords.mockResolvedValueOnce(
      page({
        items: [
          {
            job_id: "jb_1",
            record_index: 2,
            record_type: "prompt_prepared",
            created_at: "2026-11-14T10:00:10",
            payload: { purpose: "initial", blocks: [{ type: "text", text: "record two" }], redactions: [] },
          },
          {
            job_id: "jb_1",
            record_index: 3,
            record_type: "prompt_prepared",
            created_at: "2026-11-14T10:00:20",
            payload: { purpose: "initial", blocks: [{ type: "text", text: "record three" }], redactions: [] },
          },
        ],
        next_after: 3,
        has_more: false,
        revision: 5,
      }),
    );
    rerender(
      <InputDetailDrawer job={updatedJob} server={server} sessionId="cs_1" turnId="tn_1" onClose={() => {}} />,
    );
    await waitFor(() => { expect(screen.getByText("record two")).toBeTruthy(); });
    expect(screen.getByText("record three")).toBeTruthy();
    expect(screen.getByText("record one")).toBeTruthy();
    // 增量读取从本地最大索引起（after = 1，本地最大 record_index）
    const lastCall = listExecutionRecords.mock.calls[listExecutionRecords.mock.calls.length - 1];
    expect(lastCall[4]).toBe(1);
  });

  it("重连恢复（jobs REST 重读）后抽屉拿到更高修订的 job 对象并补读", async () => {
    // 首次打开：重连前服务端只有记录 1（首页 revision = 最大索引 = 1）
    const staleJob = makeJob({ execution_revision: 1 });
    listExecutionRecords.mockResolvedValueOnce(
      page({
        items: [
          {
            job_id: "jb_1",
            record_index: 1,
            record_type: "prompt_prepared",
            created_at: "2026-11-14T10:00:00",
            payload: { purpose: "initial", blocks: [{ type: "text", text: "before reconnect" }], redactions: [] },
          },
        ],
        next_after: 1,
        has_more: false,
        revision: 1,
      }),
    );
    const { rerender } = render(
      <InputDetailDrawer job={staleJob} server={server} sessionId="cs_1" turnId="tn_1" onClose={() => {}} />,
    );
    await waitFor(() => { expect(screen.getByText("before reconnect")).toBeTruthy(); });
    // 重连恢复：jobs 重读返回更高修订的 job（execution_revision 2），
    // 增量读取补回重连期间写入的记录 2（该页 revision = 最大索引 = 2）
    const recoveredJob = makeJob({ execution_revision: 2 });
    listExecutionRecords.mockResolvedValueOnce(
      page({
        items: [
          {
            job_id: "jb_1",
            record_index: 2,
            record_type: "prompt_prepared",
            created_at: "2026-11-14T10:00:30",
            payload: { purpose: "format_retry", blocks: [{ type: "text", text: "after reconnect" }], redactions: [] },
          },
        ],
        next_after: 2,
        has_more: false,
        revision: 2,
      }),
    );
    rerender(
      <InputDetailDrawer job={recoveredJob} server={server} sessionId="cs_1" turnId="tn_1" onClose={() => {}} />,
    );
    await waitFor(() => { expect(screen.getByText(/after reconnect/)).toBeTruthy(); });
    const lastCall = listExecutionRecords.mock.calls[listExecutionRecords.mock.calls.length - 1];
    expect(lastCall[4]).toBe(1);
  });
});

describe("InputDetailDrawer 修订 0 的时序竞态", () => {
  it("首页拉取期间 job 更新：首页落定后消费挂起的 after=0 重读", async () => {
    // 第一次请求挂起（首页尚未落定）；期间 job 对象更新（状态翻转 /
    // 重连恢复）——挂起的重读要在首页落定后消费
    let resolveFirst: ((value: ExecutionRecordsPage) => void) | null = null;
    listExecutionRecords.mockImplementationOnce(
      () => new Promise<ExecutionRecordsPage>((resolve) => { resolveFirst = resolve; }),
    );
    listExecutionRecords.mockResolvedValueOnce(page({ revision: 0 }));
    const runningJob = makeJob({ status: "running", execution_revision: 0 });
    const { rerender } = render(
      <InputDetailDrawer job={runningJob} server={server} sessionId="cs_1" turnId="tn_1" onClose={() => {}} />,
    );
    // 等首次请求发出（resolveFirst 已被捕获），job 更新发生在拉取期间
    await waitFor(() => { expect(listExecutionRecords).toHaveBeenCalledTimes(1); });
    const updatedJob = makeJob({ status: "cancelled", execution_revision: 0 });
    rerender(
      <InputDetailDrawer job={updatedJob} server={server} sessionId="cs_1" turnId="tn_1" onClose={() => {}} />,
    );
    // 首页落定：挂起的重读触发第二次请求
    resolveFirst!(page({ revision: 0 }));
    await waitFor(() => { expect(listExecutionRecords).toHaveBeenCalledTimes(2); });
    const secondCall = listExecutionRecords.mock.calls[1];
    expect(secondCall[4]).toBe(0);
  });
});

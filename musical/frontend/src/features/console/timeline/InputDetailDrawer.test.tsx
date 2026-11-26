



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

describe("InputDetailDrawer (agent)", () => {
  it("prepared and dispatch_attempted fix purpose", async () => {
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

    expect(screen.getByText("◆ Dispatch attempted")).toBeTruthy();
    expect(screen.getByText("◆ Dispatch attempted · repair 1 of 1")).toBeTruthy();
    expect(screen.getByText("Repair 1")).toBeTruthy();
    expect(screen.getByText("repaired prompt")).toBeTruthy();
  });

  it("has_more when Load more after (record_index deduplicate)", async () => {


    const localJob = makeJob({ execution_revision: 50 });
    const firstPageItems = Array.from({ length: 50 }, (_, i) => ({
      job_id: "jb_1",
      record_index: i + 1,
      record_type: "prompt_prepared",
      created_at: "2026-11-14T10:00:00",
      payload: { purpose: "initial", blocks: [{ type: "text", text: `record ${i + 1}` }], redactions: [] },
    }));

    listExecutionRecords.mockResolvedValueOnce(
      page({ items: firstPageItems, next_after: 50, has_more: true, revision: 51 }),
    );
    renderDrawer(localJob);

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

    expect(screen.getAllByText("record 1")).toHaveLength(1);
    expect(screen.queryByText("Load more")).toBeNull();
  });

  it("failure:Could not load input. + Retry reload success", async () => {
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

  it("without job input not ready", async () => {
    listExecutionRecords.mockResolvedValue(page({ revision: 0 }));
    renderDrawer(makeJob({ status: "running", input_availability: "unavailable", execution_revision: 0 }));
    expect(await screen.findByText("Input is not ready.")).toBeTruthy();
    expect(
      screen.getByText("The prompt appears here once the step dispatches."),
    ).toBeTruthy();
  });

  it("shows Input was not recorded when no input record exists", async () => {
    listExecutionRecords.mockResolvedValue(page({ revision: 0 }));
    renderDrawer(makeJob({ status: "completed", input_availability: "unavailable", execution_revision: 0 }));
    expect(await screen.findByText("Input was not recorded.")).toBeTruthy();
  });

  it("old legacy input (prompt + hint)", async () => {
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

describe("InputDetailDrawer and tab", () => {
  it("human: and answer (outcome driver)", async () => {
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
          request_preview: "Please confirm the deployment target",
          request_preview_truncated: false,
          answer_source: "user",
          answer_preview: "approve",
          answer_preview_truncated: false,
          outcome: "answered",
        },
      }),
    );
    await waitFor(() => { expect(screen.getByText("Please confirm the deployment target")).toBeTruthy(); });
    expect(screen.getByText("approve")).toBeTruthy();
  });

  it("loop_count_detector: result", async () => {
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

  it("OVERVIEW tab", async () => {
    listExecutionRecords.mockResolvedValue(page({ revision: 0 }));
    renderDrawer(makeJob({ execution_revision: 0 }));
    fireEvent.click(screen.getByText("OVERVIEW"));
    expect(screen.getByText(/Type: agent/)).toBeTruthy();
    expect(screen.getByText("Prompt state: dispatch_attempted")).toBeTruthy();
    expect(screen.getByText("Inputs present: 2")).toBeTruthy();
  });

  it("uses the job ID for formatter drawers and the step ID for regular drawers", async () => {
    listExecutionRecords.mockResolvedValue(page({ revision: 0 }));
    const { unmount } = render(
      <InputDetailDrawer job={makeJob({ kind: "formatter", step_id: "review", job_id: "jb_fmt1", attempt_no: null, step_type: null, execution_revision: 0 })} server={server} sessionId="cs_1" turnId="tn_1" onClose={() => {}} />,
    );
    expect(screen.getByRole("dialog", { name: "Input detail · Formatter · review · jb_fmt1" })).toBeTruthy();
    unmount();
    render(<InputDetailDrawer job={makeJob({ job_id: "jb_2", attempt_no: 2 })} server={server} sessionId="cs_1" turnId="tn_1" onClose={() => {}} />);
    expect(screen.getByRole("dialog", { name: "Input detail · Agent · design · a2" })).toBeTruthy();
  });

  it("close button trigger onClose", async () => {
    listExecutionRecords.mockResolvedValue(page({ revision: 0 }));
    const onClose = vi.fn();
    render(<InputDetailDrawer job={makeJob()} server={server} sessionId="cs_1" turnId="tn_1" onClose={onClose} />);
    fireEvent.click(screen.getByRole("button", { name: "Close" }));
    expect(onClose).toHaveBeenCalledTimes(1);
  });
});

describe("InputDetailDrawer record body (execute when)", () => {
  it("prompt empty preserve, non- text", async () => {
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

  it("human_requested: option and input show", async () => {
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
              title: "please confirm database type",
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
    await waitFor(() => { expect(screen.getByText(/please confirm database type/)).toBeTruthy(); });
    expect(screen.getByText(/options: PostgreSQL \/ MySQL/)).toBeTruthy();
    expect(screen.getByText(/input · Database type · source: db_type · missing/)).toBeTruthy();
    expect(screen.getByText(/input · migration_plan · present/)).toBeTruthy();
  });

  it("builtin_completed: input and output show", async () => {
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

  it("dispatch title follow prepared_record_index send without fix index", async () => {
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

describe("InputDetailDrawer incremental job loading", () => {
  it("after follow job new (during when)", async () => {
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

    renderDrawer(makeJob({ execution_revision: 3 }));
    await waitFor(() => { expect(screen.getByText("record three")).toBeTruthy(); });
    expect(screen.getByText("record one")).toBeTruthy();
    expect(screen.getByText("record two")).toBeTruthy();
  });

  it("failure: notice error", async () => {


    const localJob = makeJob({ execution_revision: 50 });
    const firstPageItems = Array.from({ length: 50 }, (_, i) => ({
      job_id: "jb_1",
      record_index: i + 1,
      record_type: "prompt_prepared",
      created_at: "2026-11-14T10:00:00",
      payload: { purpose: "initial", blocks: [{ type: "text", text: `record ${i + 1}` }], redactions: [] },
    }));

    listExecutionRecords
      .mockResolvedValueOnce(page({ items: firstPageItems, next_after: 50, has_more: true, revision: 51 }));
    renderDrawer(localJob);
    await waitFor(() => { expect(screen.getByText("Load more")).toBeTruthy(); });
    listExecutionRecords.mockRejectedValueOnce(new Error("network down"));
    fireEvent.click(screen.getByText("Load more"));
    await waitFor(() => { expect(screen.getByText("Could not load the next page.")).toBeTruthy(); });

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

describe("InputDetailDrawer close and", () => {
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

  it("Esc close open before", async () => {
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

describe("InputDetailDrawer execution_revision update", () => {
  it("loads new input records after the job execution revision changes", async () => {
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

    const lastCall = listExecutionRecords.mock.calls[listExecutionRecords.mock.calls.length - 1];
    expect(lastCall[4]).toBe(1);
  });

  it("restore (jobs REST) after job", async () => {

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

describe("InputDetailDrawer 0 of when", () => {
  it("job update: after after=0", async () => {


    let resolveFirst: ((value: ExecutionRecordsPage) => void) | null = null;
    listExecutionRecords.mockImplementationOnce(
      () => new Promise<ExecutionRecordsPage>((resolve) => { resolveFirst = resolve; }),
    );
    listExecutionRecords.mockResolvedValueOnce(page({ revision: 0 }));
    const runningJob = makeJob({ status: "running", execution_revision: 0 });
    const { rerender } = render(
      <InputDetailDrawer job={runningJob} server={server} sessionId="cs_1" turnId="tn_1" onClose={() => {}} />,
    );

    await waitFor(() => { expect(listExecutionRecords).toHaveBeenCalledTimes(1); });
    const updatedJob = makeJob({ status: "cancelled", execution_revision: 0 });
    rerender(
      <InputDetailDrawer job={updatedJob} server={server} sessionId="cs_1" turnId="tn_1" onClose={() => {}} />,
    );

    resolveFirst!(page({ revision: 0 }));
    await waitFor(() => { expect(listExecutionRecords).toHaveBeenCalledTimes(2); });
    const secondCall = listExecutionRecords.mock.calls[1];
    expect(secondCall[4]).toBe(0);
  });
});

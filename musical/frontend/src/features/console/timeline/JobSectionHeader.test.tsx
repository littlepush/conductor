import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import type { Job } from "../../../lib/api/types";
import { JobSection } from "./JobSectionHeader";
import type { TimelineNode } from "./model";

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
    format_retry_count: 0,
    duration_ms: 1000,
    started_at: "2026-11-14T10:00:00",
    finished_at: "2026-11-14T10:00:01",
    created_at: "2026-11-14T10:00:00",
    wait_kind: null,
    waiting_request: null,
    inputs: null,
    attempt_no: null,
    previous_job_id: null,
    ...overrides,
  };
}

function headerNode(job: Job): Extract<TimelineNode, { type: "job_header" }> {
  return { type: "job_header", key: `job_header:${job.job_id}`, sortTime: job.started_at ?? "", subagent: null, job, ordinal: 1 };
}

// 多 provider 候选的尝试标记（与 iteration 的 i{n} 同口径）：第 1 次尝试不标，
// 切换后的第 2 次起显示 a{n}；分段头的 provider 是该次尝试的实际执行者。
describe("JobSectionHeader 尝试标记（providers 候选切换）", () => {
  it("attempt_no 为第 1 次时不显示尝试标记", () => {
    render(<JobSection header={headerNode(makeJob({ attempt_no: 1 }))} nodes={[]} renderNode={() => null} />);
    expect(screen.getByText(/JOB #1 · design/).textContent).not.toContain("a1");
  });

  it("attempt_no 为 null（旧数据 / 非候选尝试）时不显示尝试标记", () => {
    render(<JobSection header={headerNode(makeJob({ attempt_no: null }))} nodes={[]} renderNode={() => null} />);
    expect(screen.getByText(/JOB #1 · design/).textContent).not.toContain("· a");
  });

  it("attempt_no ≥ 2 时芯片显示 a{n}，分段头带该次尝试的实际 provider", () => {
    render(
      <JobSection
        header={headerNode(makeJob({ attempt_no: 2, previous_job_id: "jb_0", provider: "codex" }))}
        nodes={[]}
        renderNode={() => null}
      />,
    );
    const chip = screen.getByText(/JOB #1 · design/);
    expect(chip.textContent).toContain("a2");
    expect(screen.getByText("codex")).toBeTruthy();
  });
});

describe("JobSectionHeader 执行者展示（模板执行可见性）", () => {
  it("labels sub-template wrappers without inventing an agent", () => {
    render(<JobSection header={headerNode(makeJob({ step_type: "sub_template", provider: "sub_template", started_at: null, duration_ms: null }))} nodes={[]} renderNode={() => null} />);
    expect(screen.getByText("Sub-template")).toBeTruthy();
    expect(screen.queryByText(/^sub_template$/)).toBeNull();
  });
  it("agent 步骤显示真实执行者 provider · agent，不显示类型标签", () => {
    render(
      <JobSection
        header={headerNode(makeJob({ step_type: "agent", provider: "opencode", agent: "archer" }))}
        nodes={[]}
        renderNode={() => null}
      />,
    );
    expect(screen.getByText(/opencode · archer/)).toBeTruthy();
    expect(screen.queryByText(/^Agent$/)).toBeNull();
  });

  it("human / 内置步骤显示类型标签，不显示 provider", () => {
    const { unmount } = render(
      <JobSection header={headerNode(makeJob({ step_type: "human", provider: "kimi" }))} nodes={[]} renderNode={() => null} />);
    expect(screen.getByText("Human")).toBeTruthy();
    expect(screen.queryByText(/kimi/)).toBeNull();
    unmount();
    render(
      <JobSection header={headerNode(makeJob({ step_type: "loop_count_detector", provider: "loop_count_detector" }))} nodes={[]} renderNode={() => null} />);
    expect(screen.getByText("Loop count detector")).toBeTruthy();
    unmount();
    render(
      <JobSection header={headerNode(makeJob({ step_type: "auto_reply", provider: "auto_reply" }))} nodes={[]} renderNode={() => null} />);
    expect(screen.getByText("Auto reply")).toBeTruthy();
  });
});

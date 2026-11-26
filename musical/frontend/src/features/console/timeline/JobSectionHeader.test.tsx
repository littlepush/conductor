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



describe("JobSectionHeader (providers)", () => {
  it("attempt_no 1 times when show", () => {
    render(<JobSection header={headerNode(makeJob({ attempt_no: 1 }))} nodes={[]} renderNode={() => null} />);
    expect(screen.getByText(/JOB #1 · design/).textContent).not.toContain("a1");
  });

  it("attempt_no null(old data /) when show", () => {
    render(<JobSection header={headerNode(makeJob({ attempt_no: null }))} nodes={[]} renderNode={() => null} />);
    expect(screen.getByText(/JOB #1 · design/).textContent).not.toContain("· a");
  });

  it("attempt_no ≥ 2 when show a{n}, actual provider", () => {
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

describe("JobSectionHeader (template)", () => {
  it("labels sub-template wrappers without inventing an agent", () => {
    render(<JobSection header={headerNode(makeJob({ step_type: "sub_template", provider: "sub_template", started_at: null, duration_ms: null }))} nodes={[]} renderNode={() => null} />);
    expect(screen.getByText("Sub-template")).toBeTruthy();
    expect(screen.queryByText(/^sub_template$/)).toBeNull();
  });
  it("agent step show provider · agent, show", () => {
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

  it("human / built-in step show show provider", () => {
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

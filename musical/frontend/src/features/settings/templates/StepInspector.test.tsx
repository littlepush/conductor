import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import type { StepDraft, TemplateDraft, TransitionDraft } from "./model";
import { StepInspector, type InspectorTab } from "./StepInspector";

function stepDraft(id: string): StepDraft {
  return {
    id,
    type: "agent",
    provider: "p",
    agent: null,
    thoughtLevel: null,
    workdir: undefined,
    timeoutSeconds: null,
    config: "x",
    extraInputs: [],
    outputs: [],
    extra: {},
  };
}

function transitionDraft(id: string): TransitionDraft {
  return {
    id,
    from: "a",
    // 两条规则的摘要文本刻意不同，避免测试断言撞到重复匹配
    when: id === "t1"
      ? { kind: "conditions", conditions: [{ field: "status", op: "match", value: "completed", values: [] }] }
      : { kind: "always" },
    to: { kind: "steps", ids: ["b"] },
    extra: {},
  };
}

function draftWith(transitions: TransitionDraft[]): TemplateDraft {
  return {
    name: "demo",
    entry: "a",
    steps: [stepDraft("a"), stepDraft("b")],
    transitions,
    deliverables: [],
    finalResponse: { kind: "last_step" },
    timeoutSeconds: null,
    maxParallel: null,
    onAbnormalExit: "restart",
    maxResumeDepth: null,
    formatter: null,
    extra: {},
  };
}

// Issue #110：连线可直接选中编辑后，Routes 页签整体删除。旧草稿状态里可能
// 还存着 tab="routes"，页签条已没有这一项，必须回退到 Basic 正常渲染。
describe("StepInspector 页签（Routes 页签已删除，Issue #110）", () => {
  it("tab=routes 的旧状态回退到 Basic，不渲染 Routes 页签与规则清单", () => {
    render(
      <StepInspector
        draft={draftWith([transitionDraft("t1")])}
        step={stepDraft("a")}
        tab={"routes" as InspectorTab}
        onTabChange={() => undefined}
        metadata={null}
        onPatchStep={() => undefined}
        onRemoveStep={() => undefined}
      />,
    );
    // Issue #122：面板标题固定句式 "Step Info"（不再用步骤名），Delete step 固定 footer
    expect(screen.getByText("Step Info")).toBeTruthy();
    expect(screen.getByText("Delete step")).toBeTruthy();
    expect(screen.getByText("Basic")).toBeTruthy();
    expect(screen.queryByText("Routes")).toBeNull();
    expect(screen.queryByText("Transitions out · 1")).toBeNull();
  });

  it("页签条只渲染 agent 步骤的 Basic / I/O / Advanced 三项", () => {
    render(
      <StepInspector
        draft={draftWith([])}
        step={stepDraft("a")}
        tab="basic"
        onTabChange={() => undefined}
        metadata={null}
        onPatchStep={() => undefined}
        onRemoveStep={() => undefined}
      />,
    );
    expect(screen.getByText("Basic")).toBeTruthy();
    expect(screen.getByText("I/O")).toBeTruthy();
    expect(screen.getByText("Advanced")).toBeTruthy();
    expect(screen.queryByText("Routes")).toBeNull();
  });
});

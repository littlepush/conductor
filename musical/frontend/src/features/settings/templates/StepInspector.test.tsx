import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import type { StepDraft, TemplateDraft, TransitionDraft } from "./model";
import { RoutesTab, StepInspector } from "./StepInspector";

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

describe("RoutesTab（只读清单，Issue #97）", () => {
  it("按顺序渲染规则行，没有 Add rule 按钮和行内编辑入口", () => {
    const onOpenRule = vi.fn();
    render(<RoutesTab transitions={[transitionDraft("t1"), transitionDraft("t2")]} onOpenRule={onOpenRule} />);
    expect(screen.getByText("Transitions out · 2")).toBeTruthy();
    expect(screen.getByText("status = completed → b")).toBeTruthy();
    expect(screen.getByText("always → b")).toBeTruthy();
    expect(screen.queryByText("Add rule")).toBeNull();
    expect(screen.queryByLabelText("edit rule")).toBeNull();
  });

  it("点击规则行触发 onOpenRule（携带对应规则）", () => {
    const onOpenRule = vi.fn();
    render(<RoutesTab transitions={[transitionDraft("t1"), transitionDraft("t2")]} onOpenRule={onOpenRule} />);
    const rows = screen.getAllByRole("button");
    fireEvent.click(rows[1]);
    expect(onOpenRule).toHaveBeenCalledTimes(1);
    expect(onOpenRule.mock.calls[0][0].id).toBe("t2");
  });

  it("空清单显示占位说明（创建走画布拖线），不渲染 Add rule", () => {
    render(<RoutesTab transitions={[]} onOpenRule={vi.fn()} />);
    expect(screen.getByText(/Drag a line on the canvas/)).toBeTruthy();
    expect(screen.queryByText("Add rule")).toBeNull();
  });
});

describe("StepInspector Routes 页签（浮层已移除，Issue #97）", () => {
  it("routes 页签下不再挂规则编辑浮层（无 Delete rule 表单）", () => {
    render(
      <StepInspector
        draft={draftWith([transitionDraft("t1")])}
        step={stepDraft("a")}
        tab="routes"
        onTabChange={() => undefined}
        metadata={null}
        onPatchStep={() => undefined}
        onRemoveStep={() => undefined}
        onOpenRule={() => undefined}
      />,
    );
    expect(screen.getByText("Transitions out · 1")).toBeTruthy();
    expect(screen.queryByText("Delete rule")).toBeNull();
    expect(screen.queryByLabelText("close rule editor")).toBeNull();
  });
});

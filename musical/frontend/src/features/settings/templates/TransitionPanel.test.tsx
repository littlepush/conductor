import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import type { StepDraft, TransitionDraft } from "./model";
import { TransitionPanel } from "./TransitionPanel";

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
    outputs: [{ name: "v", format: { type: "enum", values: ["通过", "需修改"] }, updateMode: "overwrite" }],
    extra: {},
  };
}

function transitionDraft(): TransitionDraft {
  return {
    id: "t1",
    from: "a",
    when: { kind: "conditions", conditions: [{ field: "output.v", op: "match", value: "通过", values: [] }] },
    to: { kind: "steps", ids: ["b"] },
    extra: {},
  };
}

describe("TransitionPanel（画布连线选中的右栏第三态）", () => {
  it("规则表单面板形态渲染：无关闭按钮、标题带源步骤与连线数", () => {
    render(
      <TransitionPanel
        transition={transitionDraft()}
        fromStep={stepDraft("a")}
        stepIds={["a", "b"]}
        lineCount={2}
        onPatch={vi.fn()}
        onRemove={vi.fn()}
      />,
    );
    expect(screen.getByText("TRANSITION · a")).toBeTruthy();
    expect(screen.getByText("2 lines on canvas")).toBeTruthy();
    // 面板形态没有浮层关闭按钮（可见性由画布选中驱动）
    expect(screen.queryByLabelText("close rule editor")).toBeNull();
    // When 分段选择器存在（RuleEditor 表单已挂载）
    expect(screen.getByRole("radiogroup", { name: "when" })).toBeTruthy();
  });

  it("点目标 chip 触发 onPatch；Delete rule 触发 onRemove", () => {
    const onPatch = vi.fn();
    const onRemove = vi.fn();
    render(
      <TransitionPanel
        transition={transitionDraft()}
        fromStep={stepDraft("a")}
        stepIds={["a", "b"]}
        lineCount={1}
        onPatch={onPatch}
        onRemove={onRemove}
      />,
    );
    fireEvent.click(screen.getByText("END"));
    expect(onPatch).toHaveBeenCalled();
    expect(onPatch.mock.calls[0][0].to).toEqual({ kind: "end" });
    fireEvent.click(screen.getByText("Delete rule"));
    expect(onRemove).toHaveBeenCalled();
  });
});

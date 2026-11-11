import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import type { BranchDraft, StepDraft } from "./model";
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
    routing: [],
    outputs: [{ name: "v", format: { type: "enum", values: ["通过", "需修改"] }, updateMode: "overwrite" }],
    extra: {},
  };
}

function branchDraft(): BranchDraft {
  return {
    id: "t1",
    when: { kind: "value", op: "match", value: "通过", values: [] },
    to: { kind: "steps", ids: ["b"] },
  };
}

// v3（#134 §4.6）：面板走 PanelShell 统一外壳（标题句式 "Transition"），第一
// 个字段 Result 说明分支挂在哪个结果上；Delete branch 固定在 footer；命中行为
// 标题用名词短语 On Match Action（#129）。
describe("TransitionPanel（画布连线选中的右栏第三态）", () => {
  it("统一外壳：句式标题、无浮层关闭按钮、Result / When / On Match Action 已挂载", () => {
    render(
      <TransitionPanel
        branch={branchDraft()}
        result="v"
        fromStep={stepDraft("a")}
        stepIds={["a", "b"]}
        onPatch={vi.fn()}
        onMoveTable={vi.fn()}
        onRemove={vi.fn()}
      />,
    );
    expect(screen.getByText("Transition")).toBeTruthy();
    // 面板形态没有浮层关闭按钮（可见性由画布选中驱动）
    expect(screen.queryByLabelText("close rule editor")).toBeNull();
    // When 分段选择器与命中行为标题存在（RuleEditor 表单已挂载）
    expect(screen.getByRole("radiogroup", { name: "when" })).toBeTruthy();
    expect(screen.getByText("On Match Action")).toBeTruthy();
  });

  it("To 下拉添加目标：选 END 触发 onPatch({ to: { kind: end } })", () => {
    const onPatch = vi.fn();
    render(
      <TransitionPanel
        branch={branchDraft()}
        result="v"
        fromStep={stepDraft("a")}
        stepIds={["a", "b"]}
        onPatch={onPatch}
        onMoveTable={vi.fn()}
        onRemove={vi.fn()}
      />,
    );
    // 已选目标 b 以 chip 呈现；b 已选中不再出现在下拉里
    expect(screen.getByText("b")).toBeTruthy();
    fireEvent.click(screen.getByText("add target…"));
    const options = screen.getAllByRole("option").map((option) => option.textContent);
    expect(options).toContain("END");
    expect(options).not.toContain("b");
    fireEvent.click(screen.getByRole("option", { name: "END" }));
    expect(onPatch.mock.calls[0][0].to).toEqual({ kind: "end" });
  });

  it("已选目标 chip 的 × 触发移除；footer 的 Delete branch 触发 onRemove", () => {
    const onPatch = vi.fn();
    const onRemove = vi.fn();
    render(
      <TransitionPanel
        branch={branchDraft()}
        result="v"
        fromStep={stepDraft("a")}
        stepIds={["a", "b"]}
        onPatch={onPatch}
        onMoveTable={vi.fn()}
        onRemove={onRemove}
      />,
    );
    fireEvent.click(screen.getByTitle("remove"));
    expect(onPatch.mock.calls[0][0].to).toEqual({ kind: "steps", ids: [] });
    fireEvent.click(screen.getByText("Delete branch"));
    expect(onRemove).toHaveBeenCalled();
  });

  it("Result 字段切换触发 onMoveTable（分支挪表）", () => {
    const onMoveTable = vi.fn();
    render(
      <TransitionPanel
        branch={branchDraft()}
        result="response"
        fromStep={stepDraft("a")}
        stepIds={["a", "b"]}
        onPatch={vi.fn()}
        onMoveTable={onMoveTable}
        onRemove={vi.fn()}
      />,
    );
    // Result 下拉展示当前表 response，切到条目 v 触发挪表
    const resultSelect = screen.getAllByRole("combobox")[0];
    fireEvent.click(resultSelect);
    fireEvent.click(screen.getByRole("option", { name: "v" }));
    expect(onMoveTable).toHaveBeenCalledWith("v");
  });
});

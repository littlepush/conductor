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

// Issue #122 改版：面板走 PanelShell 统一外壳（标题句式 "Transition"），
// Delete rule 固定在 footer；To 目标 = 下拉添加 + 已选 chips（× 移除）。
describe("TransitionPanel（画布连线选中的右栏第三态）", () => {
  it("统一外壳：句式标题、无浮层关闭按钮、规则表单已挂载", () => {
    render(
      <TransitionPanel
        transition={transitionDraft()}
        fromStep={stepDraft("a")}
        stepIds={["a", "b"]}
        onPatch={vi.fn()}
        onRemove={vi.fn()}
      />,
    );
    expect(screen.getByText("Transition")).toBeTruthy();
    // 面板形态没有浮层关闭按钮（可见性由画布选中驱动）
    expect(screen.queryByLabelText("close rule editor")).toBeNull();
    // When 分段选择器存在（RuleEditor 表单已挂载）
    expect(screen.getByRole("radiogroup", { name: "when" })).toBeTruthy();
  });

  it("To 下拉添加目标：选 END 触发 onPatch({ to: { kind: end } })", () => {
    const onPatch = vi.fn();
    render(
      <TransitionPanel
        transition={transitionDraft()}
        fromStep={stepDraft("a")}
        stepIds={["a", "b"]}
        onPatch={onPatch}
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

  it("已选目标 chip 的 × 触发移除；footer 的 Delete rule 触发 onRemove", () => {
    const onPatch = vi.fn();
    const onRemove = vi.fn();
    render(
      <TransitionPanel
        transition={transitionDraft()}
        fromStep={stepDraft("a")}
        stepIds={["a", "b"]}
        onPatch={onPatch}
        onRemove={onRemove}
      />,
    );
    fireEvent.click(screen.getByTitle("remove"));
    expect(onPatch.mock.calls[0][0].to).toEqual({ kind: "steps", ids: [] });
    fireEvent.click(screen.getByText("Delete rule"));
    expect(onRemove).toHaveBeenCalled();
  });
});

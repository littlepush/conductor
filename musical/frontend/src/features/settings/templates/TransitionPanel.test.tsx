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

function branchDraft(id = "t1"): BranchDraft {
  return {
    id,
    when: { kind: "value", op: "match", value: "通过", values: [] },
    to: { kind: "steps", ids: ["b"] },
  };
}

const noop = () => undefined;

// #143 改版：面板 = 一张 Result 分支总表（if / else if / ... / else 段落，一段
// 一根线）；顶部模式二态 Conditional / Always（多分支时 Always 禁用 + 定稿提示
// 文案）；段落选中与画布选中线双向联动（onSelectBranch / selectedBranchId）。
describe("TransitionPanel（Result 分支总表面板）", () => {
  function renderPanel(branches: BranchDraft[], overrides?: { selectedBranchId?: string | null }) {
    const onPatchBranch = vi.fn();
    const onMoveTable = vi.fn();
    const onSelectBranch = vi.fn();
    const onAddBranch = vi.fn();
    const onSetMode = vi.fn();
    const onRemoveSelected = vi.fn();
    render(
      <TransitionPanel
        fromStep={stepDraft("a")}
        result="v"
        branches={branches}
        selectedBranchId={overrides?.selectedBranchId ?? null}
        stepIds={["a", "b"]}
        onPatchBranch={onPatchBranch}
        onMoveTable={onMoveTable}
        onSelectBranch={onSelectBranch}
        onAddBranch={onAddBranch}
        onSetMode={onSetMode}
        onRemoveSelected={onRemoveSelected}
      />,
    );
    return { onPatchBranch, onMoveTable, onSelectBranch, onAddBranch, onSetMode, onRemoveSelected };
  }

  it("段落序 = 表声明序（if / else 段标），外壳标题句式不变", () => {
    renderPanel([
      { ...branchDraft("t1"), when: { kind: "value", op: "match", value: "需修改", values: [] } },
      { ...branchDraft("t2"), when: { kind: "otherwise" } },
    ]);
    expect(screen.getByText("Transition")).toBeTruthy();
    expect(screen.getByText("if")).toBeTruthy();
    expect(screen.getByText("else")).toBeTruthy();
    // 模式分段（Conditional/Always）存在
    expect(screen.getByText("Conditional")).toBeTruthy();
    expect(screen.getByText("Always")).toBeTruthy();
    // 命中行为标题（#129）
    expect(screen.getByText("On Match Action")).toBeTruthy();
  });

  it("多分支（含 else）时 Always 禁用且提示定稿文案", () => {
    const { onSetMode } = renderPanel([
      branchDraft("t1"),
      { ...branchDraft("t2"), when: { kind: "otherwise" } },
    ]);
    const alwaysRadio = screen.getByRole("radio", { name: "Always" });
    expect(alwaysRadio.getAttribute("aria-disabled")).toBe("true");
    expect(alwaysRadio.getAttribute("title")).toBe("必须先把所有的 conditional 分支删除，才能改成 always");
    // 点击被吞（onChange 不触发）
    fireEvent.click(alwaysRadio);
    expect(onSetMode).not.toHaveBeenCalled();
  });

  it("Always 模式（唯一 when:true 段）切换 Conditional：onSetMode(false)", () => {
    const onSetMode = vi.fn();
    render(
      <TransitionPanel
        fromStep={stepDraft("a")}
        result="response"
        branches={[{ id: "t1", when: { kind: "true" }, to: { kind: "steps", ids: ["b"] } }]}
        selectedBranchId="t1"
        stepIds={["a", "b"]}
        onPatchBranch={noop}
        onMoveTable={noop}
        onSelectBranch={noop}
        onAddBranch={noop}
        onSetMode={onSetMode}
        onRemoveSelected={noop}
      />,
    );
    fireEvent.click(screen.getByRole("radio", { name: "Conditional" }));
    expect(onSetMode).toHaveBeenCalledWith(false);
  });

  it("段落点击触发 onSelectBranch（反向联动：面板 → 画布选中线）", () => {
    const { onSelectBranch } = renderPanel([
      branchDraft("t1"),
      { ...branchDraft("t2"), when: { kind: "otherwise" } },
    ]);
    fireEvent.click(screen.getByRole("button", { name: "branch 1 (if)" }));
    expect(onSelectBranch).toHaveBeenCalledWith("t1");
    fireEvent.click(screen.getByRole("button", { name: "branch 2 (else)" }));
    expect(onSelectBranch).toHaveBeenCalledWith("t2");
  });

  it("段落 To 选 END：onPatchBranch({ to: { kind: end } })", () => {
    const { onPatchBranch } = renderPanel([branchDraft("t1")], { selectedBranchId: "t1" });
    fireEvent.click(screen.getByText("add target…"));
    fireEvent.click(screen.getByRole("option", { name: "END" }));
    expect(onPatchBranch.mock.calls[0][0]).toBe("t1");
    expect(onPatchBranch.mock.calls[0][1].to).toEqual({ kind: "end" });
  });

  it("footer 的 Delete branch 触发 onRemoveSelected", () => {
    const onRemoveSelected = vi.fn();
    render(
      <TransitionPanel
        fromStep={stepDraft("a")}
        result="v"
        branches={[branchDraft("t1")]}
        selectedBranchId="t1"
        stepIds={["a", "b"]}
        onPatchBranch={noop}
        onMoveTable={noop}
        onSelectBranch={noop}
        onAddBranch={noop}
        onSetMode={noop}
        onRemoveSelected={onRemoveSelected}
      />,
    );
    fireEvent.click(screen.getByText("Delete branch"));
    expect(onRemoveSelected).toHaveBeenCalled();
  });
});

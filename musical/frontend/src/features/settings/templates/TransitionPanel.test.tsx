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
    extraInputTitles: {},
    routing: [],
    outputs: [
      { name: "v", format: { type: "enum", values: ["通过", "需修改"] }, updateMode: "overwrite" },
      { name: "tags", format: { type: "list", items: { type: "string" } }, updateMode: "overwrite" },
    ],
    extra: {},
  };
}

function detectorDraft(id: string): StepDraft {
  return {
    id,
    type: "loop_count_detector",
    agent: null,
    thoughtLevel: null,
    workdir: undefined,
    timeoutSeconds: null,
    detector: { watch: "review", limit: 3 },
    config: "",
    extraInputs: [],
    extraInputTitles: {},
    routing: [],
    outputs: [],
    extra: {},
  };
}

function branchDraft(id = "t1"): BranchDraft {
  return {
    id,
    when: { kind: "conditions", atoms: [{ output: "v", op: "match", value: "通过", values: [] }] },
    to: { kind: "steps", ids: ["b"] },
  };
}

const noop = () => undefined;

// v4（#151）：面板 = 选中步骤唯一的规则表（if / else if / ... / else 段落，一段
// 一根线）；条件区 = routingCondition 行列表（合取，多条件 AND）；无条件规则
// （when: true）不渲染任何运算符 / 值控件（#149）；true 只能独占一张表——多规则
// 时 Always 禁用；段落选中与画布选中线双向联动。
describe("TransitionPanel（步骤规则表面板）", () => {
  function renderPanel(branches: BranchDraft[], overrides?: { selectedBranchId?: string | null; step?: StepDraft; watchedStepIds?: string[] }) {
    const onPatchBranch = vi.fn();
    const onSelectBranch = vi.fn();
    const onAddBranch = vi.fn();
    const onAddElse = vi.fn();
    const onSetMode = vi.fn();
    const onRemoveBranch = vi.fn();
    render(
      <TransitionPanel
        fromStep={overrides?.step ?? stepDraft("a")}
        branches={branches}
        selectedBranchId={overrides?.selectedBranchId ?? null}
        stepIds={["a", "b"]}
        watchedStepIds={overrides?.watchedStepIds ?? []}
        onPatchBranch={onPatchBranch}
        onSelectBranch={onSelectBranch}
        onAddBranch={onAddBranch}
        onAddElse={onAddElse}
        onSetMode={onSetMode}
        onRemoveBranch={onRemoveBranch}
      />,
    );
    return { onPatchBranch, onSelectBranch, onAddBranch, onAddElse, onSetMode, onRemoveBranch };
  }

  it("edits target history for sub-template rules and clears it on END", () => {
    const step = { ...stepDraft("work"), type: "sub_template" as const };
    const branch = { ...branchDraft(), conversation: "new" as const };
    const { onPatchBranch } = renderPanel([branch], { step });
    fireEvent.click(screen.getByRole("radio", { name: "Reuse" }));
    expect(onPatchBranch).toHaveBeenCalledWith(branch.id, { conversation: "reuse" });
    expect(screen.getByRole("radio", { name: "Conditional" })).toBeTruthy();
    fireEvent.click(screen.getAllByRole("combobox").find((el) => el.textContent?.includes("b"))!);
    fireEvent.click(screen.getByRole("option", { name: "END" }));
    expect(onPatchBranch).toHaveBeenLastCalledWith(branch.id, { to: { kind: "end" }, conversation: undefined });
  });

  it("段落序 = 表声明序（if / else if / else 段标），外壳标题句式不变", () => {
    renderPanel([
      { ...branchDraft("t1"), when: { kind: "conditions", atoms: [{ output: "v", op: "match", value: "需修改", values: [] }] } },
      { ...branchDraft("t2"), when: { kind: "conditions", atoms: [{ output: "v", op: "match", value: "通过", values: [] }] } },
      { ...branchDraft("t3"), when: { kind: "otherwise" } },
    ]);
    expect(screen.getByText("Transition")).toBeTruthy();
    expect(screen.getByText("if")).toBeTruthy();
    expect(screen.getByText("else if")).toBeTruthy();
    expect(screen.getByText("else")).toBeTruthy();
    // 模式分段（Conditional/Always）存在
    expect(screen.getByText("Conditional")).toBeTruthy();
    expect(screen.getByText("Always")).toBeTruthy();
    // 命中行为标题（#129）：非默认段落各一段
    expect(screen.getAllByText("On Match Action")).toHaveLength(2);
  });

  it("多规则时 Always 禁用且提示与服务端校验同口径的文案", () => {
    const { onSetMode } = renderPanel([
      branchDraft("t1"),
      { ...branchDraft("t2"), when: { kind: "otherwise" } },
    ]);
    const alwaysRadio = screen.getByRole("radio", { name: "Always" });
    expect(alwaysRadio.getAttribute("aria-disabled")).toBe("true");
    expect(alwaysRadio.getAttribute("title")).toBe("when=true must be the only rule — delete the other rules first");
    // 点击被吞（onChange 不触发）
    fireEvent.click(alwaysRadio);
    expect(onSetMode).not.toHaveBeenCalled();
  });

  it("无条件规则不渲染任何运算符 / 值控件（#149：Always 段不得出现 = match 下拉）", () => {
    renderPanel([{ id: "t1", when: { kind: "true" }, to: { kind: "steps", ids: ["b"] } }]);
    // 无 "= match" 操作符下拉、无条目选择器、无值输入
    // 无条件规则不渲染运算符（#149）；操作符只显示符号（#157）
    expect(screen.queryByText("=")).toBeNull();
    expect(screen.queryByText("∈")).toBeNull();
    expect(screen.queryByPlaceholderText("entry")).toBeNull();
    expect(screen.queryByPlaceholderText("value")).toBeNull();
    // 加条件按钮也不出现（true 独占，条件行无意义）
    expect(screen.queryByText("Add condition (AND)")).toBeNull();
  });

  it("Always 模式（唯一 when:true 段）切换 Conditional：onSetMode(false)", () => {
    const onSetMode = vi.fn();
    render(
      <TransitionPanel
        fromStep={stepDraft("a")}
        branches={[{ id: "t1", when: { kind: "true" }, to: { kind: "steps", ids: ["b"] } }]}
        selectedBranchId="t1"
        stepIds={["a", "b"]}
        watchedStepIds={[]}
        onPatchBranch={noop}
        onSelectBranch={noop}
        onAddBranch={noop}
        onAddElse={noop}
        onSetMode={onSetMode}
        onRemoveBranch={noop}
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

  it("段落 To 选 END：单选值在位（#156），点开改选 END → onPatchBranch({ to: { kind: end } })", () => {
    const { onPatchBranch } = renderPanel([branchDraft("t1")], { selectedBranchId: "t1" });
    // 单选形态：当前目标 b 值在位显示（不再有 add target… 占位）
    fireEvent.click(screen.getByText("b"));
    fireEvent.click(screen.getByRole("option", { name: "END" }));
    expect(onPatchBranch.mock.calls[0][0]).toBe("t1");
    expect(onPatchBranch.mock.calls[0][1].to).toEqual({ kind: "end" });
  });

  it("To 单选形态（#156）：单目标值在位显示，点开即改选", () => {
    const { onPatchBranch } = renderPanel(
      [{ ...branchDraft("t1"), to: { kind: "steps", ids: ["a"] } }],
      { selectedBranchId: "t1" },
    );
    // 当前目标直接显示在字段位（不渲染 chips 行、无 add target… 占位）
    expect(screen.getByText("a")).toBeTruthy();
    expect(screen.queryByText("add target…")).toBeNull();
    // 点开改选
    fireEvent.click(screen.getByText("a"));
    fireEvent.click(screen.getByRole("option", { name: "b" }));
    expect(onPatchBranch.mock.calls[0][0]).toBe("t1");
    expect(onPatchBranch.mock.calls[0][1].to).toEqual({ kind: "steps", ids: ["b"] });
  });

  it("To 多目标扩展态（#156）：两目标以上渲染 chips 与追加下拉", () => {
    renderPanel(
      [{ ...branchDraft("t1"), to: { kind: "steps", ids: ["a", "b"] } }],
      { selectedBranchId: "t1" },
    );
    // 多目标态：追加下拉 + chips 行（chips 由渲染分支给出；这里验证下拉占位回归）
    expect(screen.getByText("add target…")).toBeTruthy();
  });

  it("条件行编辑：换操作符 in / 换值 / 换条目 / 删行 / Add condition (AND)", () => {
    const { onPatchBranch } = renderPanel([branchDraft("t1")], { selectedBranchId: "t1" });
    // 操作符切换：match → in（操作符显示只留符号，#157）
    fireEvent.click(screen.getByText("="));
    fireEvent.click(screen.getByRole("option", { name: "∈" }));
    const firstCall = onPatchBranch.mock.calls[0];
    expect(firstCall[0]).toBe("t1");
    expect(firstCall[1].when).toEqual({
      kind: "conditions",
      // 单值切多值：已填的单值搬进操作数清单（value 字段对 in 无意义，原样保留以便切回）
      atoms: [{ output: "v", op: "in", value: "通过", values: ["通过"] }],
    });
    // 加条件（AND）：追加一颗原子（首个可作条件条目 = v，enum 取首枚举值）
    onPatchBranch.mockClear();
    fireEvent.click(screen.getByText("Add condition (AND)"));
    expect(onPatchBranch.mock.calls[0][1].when.kind).toBe("conditions");
    // 删行：移除首颗原子
    onPatchBranch.mockClear();
    fireEvent.click(screen.getByRole("button", { name: "remove condition 1" }));
    expect(onPatchBranch.mock.calls[0][1].when).toEqual({ kind: "conditions", atoms: [] });
  });

  it("detector 步骤：条件行条目选择器只列内置 loop", () => {
    renderPanel(
      [
        {
          id: "t1",
          when: { kind: "conditions", atoms: [{ output: "loop", op: "match", value: "true", values: [] }] },
          to: { kind: "steps", ids: ["b"] },
        },
      ],
      { selectedBranchId: "t1", step: detectorDraft("loop_check") },
    );
    fireEvent.click(screen.getByText("loop")); // 条目选择器当前值
    expect(screen.getAllByRole("option", { name: "loop" }).length).toBeGreaterThan(0);
    expect(screen.queryByRole("option", { name: "v" })).toBeNull();
    expect(screen.queryByRole("option", { name: "tags" })).toBeNull();
  });

  // auto_reply (Issue #276, templates.md §4.4.4): the table is fixed to exactly
  // two auto_reply = true/false single-condition rules — the UI no longer
  // offers operations that would create any other shape.
  describe("auto_reply 规则表（协议固定两条单条件规则）", () => {
    function autoReplyStep(): StepDraft {
      return {
        ...detectorDraft("gate"),
        type: "auto_reply",
        detector: undefined,
        autoReply: { maxReplyCount: 2, content: "Again" },
      };
    }

    function autoReplyBranch(id: string, value: "true" | "false"): BranchDraft {
      return {
        id,
        when: { kind: "conditions", atoms: [{ output: "auto_reply", op: "match", value, values: [] }] },
        to: { kind: "steps", ids: ["b"] },
      };
    }

    it("隐藏 Mode 行 / Add condition / On Match Action / Add else；单条件行不可删除、操作符只有 =", () => {
      renderPanel([autoReplyBranch("t1", "true")], { step: autoReplyStep() });
      expect(screen.queryByText("Conditional")).toBeNull();
      expect(screen.queryByText("Always")).toBeNull();
      expect(screen.queryByText("Add condition (AND)")).toBeNull();
      expect(screen.queryByText("On Match Action")).toBeNull();
      expect(screen.queryByText("Add else")).toBeNull();
      // A second rule can still be added while only one exists.
      expect(screen.getByText("Add branch")).toBeTruthy();
      // The condition row is fixed: no removal button, operator pinned to match (=).
      expect(screen.queryByRole("button", { name: "remove condition 1" })).toBeNull();
      fireEvent.click(screen.getByText("="));
      expect(screen.getAllByRole("option", { name: "=" }).length).toBeGreaterThan(0);
      expect(screen.queryByRole("option", { name: "∈" })).toBeNull();
    });

    it("两条规则后隐藏 Add branch（不允许第三条规则）", () => {
      renderPanel([autoReplyBranch("t1", "true"), autoReplyBranch("t2", "false")], { step: autoReplyStep() });
      expect(screen.queryByText("Add branch")).toBeNull();
      expect(screen.queryByText("Add else")).toBeNull();
    });
  });

  it("Add branch 插在 else 之前；Add else 只在无默认规则时出现", () => {
    const { onAddBranch, onAddElse } = renderPanel([branchDraft("t1")]);
    fireEvent.click(screen.getByText("Add branch"));
    expect(onAddBranch).toHaveBeenCalledWith(1); // 无 else → 追加为末段
    fireEvent.click(screen.getByText("Add else"));
    expect(onAddElse).toHaveBeenCalled();
  });

  it("多条同目标无 continue 规则的「仅首条可达」提示行", () => {
    renderPanel([
      { ...branchDraft("t1"), when: { kind: "conditions", atoms: [{ output: "v", op: "match", value: "通过", values: [] }] } },
      { ...branchDraft("t2"), when: { kind: "conditions", atoms: [{ output: "v", op: "match", value: "需修改", values: [] }] } },
      { ...branchDraft("t3"), when: { kind: "otherwise" } },
    ]);
    expect(screen.getByText("Target b has multiple rules without continue; only the first is reachable (order is priority)")).toBeTruthy();
  });

  it("分支菜单删除所在分支，不改变当前选中的分支", () => {
    const { onRemoveBranch, onSelectBranch } = renderPanel(
      [branchDraft("t1"), branchDraft("t2")],
      { selectedBranchId: "t1" },
    );
    expect(screen.queryByText("Delete branch")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Actions for branch 2" }));
    expect(screen.getByRole("menu", { name: "Branch 2 actions" })).toBeTruthy();
    expect(onSelectBranch).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("menuitem", { name: "Delete branch" }));
    expect(onRemoveBranch).toHaveBeenCalledWith("t2");
    expect(onSelectBranch).not.toHaveBeenCalled();
  });

  it("分支菜单支持 Escape 关闭", () => {
    renderPanel([branchDraft("t1")]);
    const trigger = screen.getByRole("button", { name: "Actions for branch 1" });
    fireEvent.click(trigger);
    expect(screen.getByRole("menuitem", { name: "Delete branch" })).toBeTruthy();
    fireEvent.keyDown(screen.getByRole("menuitem", { name: "Delete branch" }), { key: "Escape" });
    expect(screen.queryByRole("menuitem", { name: "Delete branch" })).toBeNull();
    expect(document.activeElement).toBe(trigger);
  });

  // ---- reset 开关（Issue #158：进入被探测步骤的规则宣告新一轮循环） ----

  it("目标是单一步骤且为 detector 的 watch 时渲染 reset 开关，On 触发 reset=true 补丁", () => {
    const { onPatchBranch } = renderPanel([branchDraft("t1")], { watchedStepIds: ["b"] });
    expect(screen.getByText("Reset Loop Count")).toBeTruthy();
    fireEvent.click(screen.getByRole("radio", { name: "On" }));
    expect(onPatchBranch).toHaveBeenCalledWith("t1", { reset: true });
  });

  it("目标不是任何 detector 的 watch 时不渲染 reset 开关", () => {
    renderPanel([branchDraft("t1")], { watchedStepIds: [] });
    expect(screen.queryByText("Reset Loop Count")).toBeNull();
  });

  it("多目标规则不渲染 reset 开关", () => {
    renderPanel([{ ...branchDraft("t1"), to: { kind: "steps", ids: ["b", "a"] } }], { watchedStepIds: ["b"] });
    expect(screen.queryByText("Reset Loop Count")).toBeNull();
  });

  it("目标为 end 的规则不渲染 reset 开关", () => {
    renderPanel([{ ...branchDraft("t1"), to: { kind: "end" } }], { watchedStepIds: ["b"] });
    expect(screen.queryByText("Reset Loop Count")).toBeNull();
  });

  it("continue 规则不渲染 reset 开关（reset 与 continue 不得组合，服务端校验同口径）", () => {
    renderPanel([{ ...branchDraft("t1"), continue: true }], { watchedStepIds: ["b"] });
    expect(screen.queryByText("Reset Loop Count")).toBeNull();
  });

  it("已声明 reset 的规则改目标为非 watch 步骤时自动清除 reset（避免保存被拒）", () => {
    const { onPatchBranch } = renderPanel(
      [{ ...branchDraft("t1"), reset: true }],
      { watchedStepIds: ["b"] },
    );
    // 开关在位（reset 已声明）
    expect(screen.getByText("Reset Loop Count")).toBeTruthy();
    // 目标下拉（显示值 b 的 combobox）改选非 watch 步骤 a：补丁带 to 之外还带 reset=false
    const toSelect = screen.getAllByRole("combobox").find((el) => el.textContent === "b");
    expect(toSelect).toBeTruthy();
    fireEvent.click(toSelect!);
    fireEvent.click(screen.getByRole("option", { name: "a" }));
    expect(onPatchBranch).toHaveBeenCalledWith("t1", { to: { kind: "steps", ids: ["a"] }, reset: false });
  });

  it("continue 转向 Continue 时自动清除已声明的 reset", () => {
    const { onPatchBranch } = renderPanel(
      [{ ...branchDraft("t1"), reset: true }],
      { watchedStepIds: ["b"] },
    );
    fireEvent.click(screen.getByRole("radio", { name: "Continue" }));
    expect(onPatchBranch).toHaveBeenCalledWith("t1", { continue: true, reset: false });
  });
});

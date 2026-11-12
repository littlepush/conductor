import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";


import type { OutputEntry, StepDraft, TemplateDraft } from "./model";
import { IoTab, StepInspector, type InspectorTab } from "./StepInspector";

function stepDraft(id: string, outputs: OutputEntry[] = []): StepDraft {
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
    outputs,
    extra: {},
  };
}

function humanDraft(id: string, outputs: OutputEntry[] = []): StepDraft {
  return { ...stepDraft(id, outputs), type: "human", provider: undefined };
}

function draftWith(steps: StepDraft[]): TemplateDraft {
  return {
    name: "demo",
    entry: steps[0]?.id ?? "a",
    steps,
    finalResponse: { kind: "last_step" },
    timeoutSeconds: null,
    maxParallel: null,
    onAbnormalExit: "restart",
    maxResumeDepth: null,
    formatter: null,
    extra: {},
  };
}

// Issue #110：连线可直接选中编辑后 Routes 页签整体删除。旧草稿状态里可能
// 还存着 tab="routes"，页签条已没有这一项，必须回退到 Basic 正常渲染。
describe("StepInspector 页签（Routes 页签已删除，Issue #110）", () => {
  it("tab=routes 的旧状态回退到 Basic，不渲染 Routes 页签与规则清单", () => {
    render(
      <StepInspector
        draft={draftWith([stepDraft("a"), stepDraft("b")])}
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
        draft={draftWith([stepDraft("a")])}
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

// v4（#151）：Outputs 区首行 = 内置条目只读行（执行输出 / 提交文本，禁止编辑
// 删除，不出现数据层键名）；Format 下拉没有 origin；human 步骤只允许 enum；
// via 已删除。
describe("步骤名提交制（Issue #165）", () => {
  const setup = () => {
    const onPatchStep = vi.fn();
    render(
      <StepInspector
        draft={draftWith([stepDraft("design"), stepDraft("review")])}
        step={stepDraft("review")}
        tab={"Basic" as InspectorTab}
        onTabChange={() => undefined}
        metadata={null}
        onPatchStep={onPatchStep}
        onRemoveStep={() => undefined}
      />,
    );
    const input = screen.getByRole("textbox", { name: "step name" }) as HTMLInputElement;
    return { onPatchStep, input };
  };

  it("输入过程不提交改名（逐键不落草稿）", () => {
    const { onPatchStep, input } = setup();
    fireEvent.change(input, { target: { value: "design" } });
    fireEvent.change(input, { target: { value: "design_" } });
    expect(onPatchStep).not.toHaveBeenCalled();
  });

  it("与其他步骤重名时编辑中标红，blur / Enter 均不提交", () => {
    const { onPatchStep, input } = setup();
    fireEvent.change(input, { target: { value: "design" } });
    // 编辑中即标红（error 提示只在草稿未提交时存在）
    expect(document.body.textContent).toContain("duplicate step id");
    fireEvent.blur(input);
    expect(onPatchStep).not.toHaveBeenCalled();
    fireEvent.change(input, { target: { value: "design" } });
    fireEvent.keyDown(input, { key: "Enter" });
    expect(onPatchStep).not.toHaveBeenCalled();
  });

  it("合法新名在 blur / Enter 时提交", () => {
    const { onPatchStep, input } = setup();
    fireEvent.change(input, { target: { value: "design_loop_detect" } });
    fireEvent.blur(input);
    expect(onPatchStep).toHaveBeenCalledWith({ id: "design_loop_detect" });
  });
});

describe("IoTab（v4 内置条目与条目格式）", () => {
  it("agent 步骤：Outputs 首行渲染 StepResponse 只读行，无编辑 / 删除入口", () => {
    render(<IoTab draft={draftWith([stepDraft("a"), stepDraft("b")])} step={stepDraft("a")} isHuman={false} onPatchStep={() => undefined} />);
    expect(screen.getByText("StepResponse")).toBeTruthy();
    expect(screen.getByText("builtin")).toBeTruthy();
    // 只读行没有条目名输入框与删除按钮
    expect(screen.queryByLabelText("output entry name")).toBeNull();
    expect(screen.queryByLabelText("remove entry")).toBeNull();
  });

  it("human 步骤：内置行同样显示 StepResponse，Outputs 标题标注 enum only", () => {
    render(<IoTab draft={draftWith([humanDraft("h"), stepDraft("b")])} step={humanDraft("h")} isHuman onPatchStep={() => undefined} />);
    expect(screen.getByText("StepResponse")).toBeTruthy();
    expect(screen.getByText("Outputs · enum only")).toBeTruthy();
  });

  it("Format 下拉无 origin 选项；Add output 默认建 enum 条目", () => {
    const onPatchStep = vi.fn();
    render(<IoTab draft={draftWith([stepDraft("a"), stepDraft("b")])} step={stepDraft("a")} isHuman={false} onPatchStep={onPatchStep} />);
    fireEvent.click(screen.getByText("Add output"));
    expect(onPatchStage(onPatchStep).outputs[0]).toEqual({
      name: "",
      format: { type: "enum", values: [] },
      updateMode: "overwrite",
    });
  });

  it("条目卡片不渲染 Via 字段（v4 已删除）", () => {
    render(
      <IoTab
        draft={draftWith([stepDraft("a", [{ name: "verdict", format: { type: "enum", values: ["通过"] }, updateMode: "overwrite" }]), stepDraft("b")])}
        step={stepDraft("a")}
        isHuman={false}
        onPatchStep={() => undefined}
      />,
    );
    expect(screen.queryByText("Via")).toBeNull();
    expect(screen.queryByText("formatter job")).toBeNull();
    expect(screen.queryByText("llm endpoint")).toBeNull();
  });
});

/** 从 onPatchStep 的调用里取 outputs 补丁。 */
function onPatchStage(spy: ReturnType<typeof vi.fn>): { outputs: OutputEntry[] } {
  const call = spy.mock.calls[spy.mock.calls.length - 1];
  return call[0] as { outputs: OutputEntry[] };
}

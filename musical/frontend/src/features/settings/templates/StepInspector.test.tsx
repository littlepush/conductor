import { fireEvent, render, screen, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";


import type { MetadataEnvelope } from "../../../lib/api/types";
import type { OutputEntry, ProviderCandidate, StepDraft, TemplateDraft } from "./model";
import { BasicTab, IoTab, StepInspector, type InspectorTab } from "./StepInspector";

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
    extraInputTitles: {},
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

  it("keeps an imprecise format retry value as text", () => {
    const onPatchStep = vi.fn();
    render(
      <StepInspector
        draft={draftWith([stepDraft("a")])}
        step={stepDraft("a")}
        tab="advanced"
        onTabChange={() => undefined}
        metadata={null}
        onPatchStep={onPatchStep}
        onRemoveStep={() => undefined}
      />,
    );

    fireEvent.change(screen.getByRole("textbox", { name: "format retries" }), {
      target: { value: "1.0000000000000001" },
    });

    expect(onPatchStep).toHaveBeenLastCalledWith({ formatRetries: "1.0000000000000001" });
  });

  it("accepts a positive decimal step timeout", () => {
    const onPatchStep = vi.fn();
    render(
      <StepInspector
        draft={draftWith([stepDraft("a")])}
        step={stepDraft("a")}
        tab="basic"
        onTabChange={() => undefined}
        metadata={null}
        onPatchStep={onPatchStep}
        onRemoveStep={() => undefined}
      />,
    );

    fireEvent.change(screen.getByRole("textbox", { name: "step timeout seconds" }), {
      target: { value: "1.5" },
    });

    expect(onPatchStep).toHaveBeenLastCalledWith({ timeoutSeconds: 1.5 });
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
  it("offers the built-in original requirement input", () => {
    const onPatchStep = vi.fn();
    const step = stepDraft("a");
    render(<IoTab draft={draftWith([step])} step={step} isHuman={false} onPatchStep={onPatchStep} />);
    fireEvent.click(screen.getByRole("combobox"));
    expect(screen.getByRole("option", { name: /Original requirement/ })).toBeTruthy();
    fireEvent.click(screen.getByRole("option", { name: /Original requirement/ }));
    expect(onPatchStep).toHaveBeenCalledWith({
      extraInputs: ["OriginalRequirement"],
      extraInputTitles: {},
    });
    expect(screen.getByText(/startup input is delivered only to its starting execution/)).toBeTruthy();
  });

  it("keeps a legacy output named OriginalRequirement as a declared artifact", () => {
    const onPatchStep = vi.fn();
    const writer = stepDraft("writer", [
      {
        name: "OriginalRequirement",
        format: { type: "string" },
        updateMode: "overwrite",
      },
    ]);
    const reader = stepDraft("reader");
    render(
      <IoTab
        draft={draftWith([writer, reader])}
        step={reader}
        isHuman={false}
        onPatchStep={onPatchStep}
      />,
    );
    fireEvent.click(screen.getByRole("combobox"));
    expect(screen.getByRole("option", { name: /Writer · OriginalRequirement/ })).toBeTruthy();
    expect(screen.queryByRole("option", { name: /Original requirement · Turn input/ })).toBeNull();
    expect(screen.queryByText(/read the task's initial request/)).toBeNull();
  });

  it("does not show the system input while editing its legacy writer", () => {
    const onPatchStep = vi.fn();
    const writer = stepDraft("writer", [
      {
        name: "OriginalRequirement",
        format: { type: "string" },
        updateMode: "overwrite",
      },
    ]);
    render(
      <IoTab
        draft={draftWith([writer, stepDraft("reader")])}
        step={writer}
        isHuman={false}
        onPatchStep={onPatchStep}
      />,
    );
    fireEvent.click(screen.getAllByRole("combobox")[0]);
    expect(screen.queryByRole("option", { name: /Original requirement/ })).toBeNull();
    expect(screen.queryByText(/read the task's initial request/)).toBeNull();
  });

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

  it("removes the prompt title when its additional input is removed", () => {
    const onPatchStep = vi.fn();
    const source = stepDraft("source", [
      { name: "plan", format: { type: "string" }, updateMode: "overwrite" },
    ]);
    const reader = {
      ...stepDraft("reader"),
      extraInputs: ["plan"],
      extraInputTitles: { plan: "Approved plan" },
    };
    render(
      <IoTab
        draft={draftWith([source, reader])}
        step={reader}
        isHuman={false}
        onPatchStep={onPatchStep}
      />,
    );

    fireEvent.click(screen.getByRole("button", { name: "Remove input plan" }));
    expect(onPatchStep).toHaveBeenCalledWith({ extraInputs: [], extraInputTitles: {} });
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

  // Issue #198：instruction 是 formatter 的提取意图说明，条目卡提供输入框；
  // human 步骤的条目走提交侧选项校验（无 formatter），不展示。
  it("条目卡渲染 Instruction 输入框：回显已有值，输入与清空都更新 format", () => {
    const onPatchStep = vi.fn();
    const step = stepDraft("a", [
      { name: "todos", format: { type: "list", items: { type: "string" }, instruction: "提取待办清单的每个条目" }, updateMode: "overwrite" },
    ]);
    render(<IoTab draft={draftWith([step, stepDraft("b")])} step={step} isHuman={false} onPatchStep={onPatchStep} />);
    const input = screen.getByLabelText("output entry format instruction") as HTMLInputElement;
    expect(input.value).toBe("提取待办清单的每个条目");
    fireEvent.change(input, { target: { value: "每条只保留一句话说明" } });
    expect(onPatchStage(onPatchStep).outputs[0].format.instruction).toBe("每条只保留一句话说明");
    fireEvent.change(input, { target: { value: "   " } });
    expect(onPatchStage(onPatchStep).outputs[0].format.instruction).toBeUndefined();
  });

  it("keeps an imprecise number boundary as text", () => {
    const onPatchStep = vi.fn();
    const step = stepDraft("a", [
      { name: "score", format: { type: "number" }, updateMode: "overwrite" },
    ]);
    render(
      <IoTab
        draft={draftWith([step])}
        step={step}
        isHuman={false}
        onPatchStep={onPatchStep}
      />,
    );

    fireEvent.change(screen.getByRole("textbox", { name: "number min" }), {
      target: { value: "1.0000000000000001" },
    });

    expect(onPatchStage(onPatchStep).outputs[0].format.min).toBe("1.0000000000000001");
  });

  it("human 步骤的条目卡不渲染 Instruction 字段", () => {
    const human = humanDraft("h", [{ name: "verdict", format: { type: "enum", values: ["通过"] }, updateMode: "overwrite" }]);
    render(<IoTab draft={draftWith([human, stepDraft("b")])} step={human} isHuman onPatchStep={() => undefined} />);
    expect(screen.queryByText("Instruction")).toBeNull();
    expect(screen.queryByLabelText("output entry format instruction")).toBeNull();
  });
});

/** 从 onPatchStep 的调用里取 outputs 补丁。 */
function onPatchStage(spy: ReturnType<typeof vi.fn>): { outputs: OutputEntry[] } {
  const call = spy.mock.calls[spy.mock.calls.length - 1];
  return call[0] as { outputs: OutputEntry[] };
}

// Issue #176：Type 下拉切换是唯一改类型的入口（#167/#168）。切换必须同时清理
// agent 专属字段（provider/agent/thought_level/model），否则 agent 建步时自动填的
// 默认 provider 会残留进草稿，服务端对 human / detector 禁止声明这些键，
// 保存与校验会报出用户从未填写过的字段。
describe("Type 切换清理 agent 专属字段（Issue #176）", () => {
  /** 渲染步骤的 Basic 页签，点击 Type 下拉里 label 对应的选项。 */
  function pickType(step: StepDraft, optionLabel: string, onPatchStep: (patch: Partial<StepDraft>) => void) {
    render(
      <StepInspector
        draft={draftWith([step])}
        step={step}
        tab="basic"
        onTabChange={() => undefined}
        metadata={null}
        onPatchStep={onPatchStep}
        onRemoveStep={() => undefined}
      />,
    );
    // Basic 页签里 Type 是第一个下拉（agent 步骤后面还有 Provider / Agent）
    const typeTrigger = screen.getAllByRole("combobox")[0];
    fireEvent.click(typeTrigger);
    fireEvent.click(screen.getByRole("option", { name: optionLabel }));
  }

  it("agent 步骤切成 human：provider 归 undefined，agent/thoughtLevel/model 归 null", () => {
    const onPatchStep = vi.fn();
    const step = { ...stepDraft("a"), agent: "clara", thoughtLevel: "high", model: "m" };
    pickType(step, "human", onPatchStep);
    expect(onPatchStep).toHaveBeenCalledWith({
      type: "human",
      provider: undefined,
      agent: null,
      thoughtLevel: null,
      model: null,
      defaultValue: undefined,
      detector: undefined,
    });
  });

  it("human 步骤切回 agent：provider 归空串（省略 = 运行期用默认 provider）", () => {
    const onPatchStep = vi.fn();
    pickType(humanDraft("h"), "agent", onPatchStep);
    expect(onPatchStep).toHaveBeenCalledWith({
      type: "agent",
      provider: "",
      agent: null,
      thoughtLevel: null,
      model: null,
      defaultValue: null,
      detector: undefined,
    });
  });

  it("agent 步骤切成 loop detector：同样清理，detector 初始化 watch/limit", () => {
    const onPatchStep = vi.fn();
    pickType(stepDraft("a"), "loop detector", onPatchStep);
    expect(onPatchStep).toHaveBeenCalledWith({
      type: "loop_count_detector",
      provider: undefined,
      agent: null,
      thoughtLevel: null,
      model: null,
      defaultValue: null,
      detector: { watch: "", limit: 3 },
    });
  });

  it("detector 切成 human：detector 保留（序列化只对 detector 写 watch/limit，切回不丢填写值）", () => {
    const onPatchStep = vi.fn();
    const step = { ...stepDraft("a"), type: "loop_count_detector" as const, provider: undefined, detector: { watch: "review", limit: 5 } };
    pickType(step, "human", onPatchStep);
    expect(onPatchStep).toHaveBeenCalledWith({
      type: "human",
      provider: undefined,
      agent: null,
      thoughtLevel: null,
      model: null,
      defaultValue: undefined,
      detector: { watch: "review", limit: 5 },
    });
  });
});

// Issue #209: agent / thought / model option lists belong to the provider.
// Switching the Provider dropdown must clear all three (model was already
// cleared, agent / thought were not), otherwise a stale value from another
// provider survives into the saved template — a codex step keeping kimi's
// "auto" agent then fails at startup with startup_check_failed.
describe("Provider switch clears provider-scoped fields (Issue #209)", () => {
  function envelopeWithProviders(...names: string[]): MetadataEnvelope {
    return {
      baton_version: "0.0.0",
      generated_at: "",
      providers: names.map((name) => ({
        provider: name,
        ok: true,
        agent: null,
        scope: { mode: "global", workdir: null },
        duration_ms: null,
        models: [],
        agents: [],
        thought_levels: [],
      })),
    };
  }

  it("nulls agent / thoughtLevel / model together with the new provider", () => {
    const onPatchStep = vi.fn();
    const step = { ...stepDraft("a"), provider: "codex", agent: "auto", thoughtLevel: "high", model: "m" };
    render(
      <StepInspector
        draft={draftWith([step])}
        step={step}
        tab="basic"
        onTabChange={() => undefined}
        metadata={envelopeWithProviders("codex", "kimi")}
        onPatchStep={onPatchStep}
        onRemoveStep={() => undefined}
      />,
    );
    // Basic tab of an agent step: Type is the first combobox, Provider the second
    const providerTrigger = screen.getAllByRole("combobox")[1];
    fireEvent.click(providerTrigger);
    fireEvent.click(screen.getByRole("option", { name: "kimi" }));
    expect(onPatchStep).toHaveBeenCalledWith({
      provider: "kimi",
      agent: null,
      thoughtLevel: null,
      model: null,
    });
  });
});


describe("StepResponse consume control", () => {
  it.each(["agent", "human", "loop_count_detector"] as const)("%s can edit the built-in consume setting", (type) => {
    const step = { ...stepDraft("a"), type, stepResponseConsume: "once" as const };
    const patch = vi.fn();
    const props = { draft: draftWith([step]), step, tab: type === "loop_count_detector" ? "basic" as const : "io" as const, metadata: null, onPatchStep: patch, onTabChange: vi.fn(), onRemoveStep: vi.fn() };
    render(<StepInspector {...props} />);
    if (type !== "loop_count_detector") {
      const entry = screen.getByLabelText("builtin output entry");
      expect(within(entry).getByText("StepResponse")).toBeTruthy();
      expect(within(entry).getByRole("radiogroup", { name: "StepResponse consume mode" })).toBeTruthy();
    }
    const group = screen.getByRole("radiogroup", { name: "StepResponse consume mode" });
    expect(group.querySelector('[aria-checked="true"]')?.textContent).toBe("once");
    fireEvent.click(group.querySelectorAll("button")[0]);
    expect(patch).toHaveBeenCalledWith({ stepResponseConsume: "always" });
    fireEvent.click(group.querySelectorAll("button")[1]);
    expect(patch).toHaveBeenCalledWith({ stepResponseConsume: "once" });
  });
});

// auto_reply（Issue #276）：Basic 页签只有 Max reply count / Auto reply content /
// StepResponse consume 三个控件（没有 I/O / Advanced 页签，没有 Instruction）。
describe("auto reply 步骤（Issue #276）", () => {
  /** 渲染步骤的 Basic 页签，点击 Type 下拉里 label 对应的选项。 */
  function pickTypeOption(step: StepDraft, optionLabel: string, onPatchStep: (patch: Partial<StepDraft>) => void) {
    render(
      <StepInspector
        draft={draftWith([step])}
        step={step}
        tab="basic"
        onTabChange={() => undefined}
        metadata={null}
        onPatchStep={onPatchStep}
        onRemoveStep={() => undefined}
      />,
    );
    const typeTrigger = screen.getAllByRole("combobox")[0];
    fireEvent.click(typeTrigger);
    fireEvent.click(screen.getByRole("option", { name: optionLabel }));
  }

  function autoReplyStep(): StepDraft {
    return {
      ...stepDraft("reply_1"),
      type: "auto_reply",
      provider: undefined,
      autoReply: { maxReplyCount: 2, content: "Ask again" },
    };
  }

  it("只有 Basic 页签，渲染两个参数控件与 Consume 控件", () => {
    const step = autoReplyStep();
    render(<StepInspector draft={draftWith([step])} step={step} tab="basic" onTabChange={() => undefined}
      metadata={null} onPatchStep={() => undefined} onRemoveStep={() => undefined} />);
    expect(screen.getByText("Basic")).toBeTruthy();
    expect(screen.queryByText("I/O")).toBeNull();
    expect(screen.queryByText("Advanced")).toBeNull();
    expect(screen.getByText("Max reply count")).toBeTruthy();
    expect(screen.getByRole("textbox", { name: "max reply count" })).toBeTruthy();
    expect(screen.getByRole("textbox", { name: "auto reply content" })).toBeTruthy();
    const group = screen.getByRole("radiogroup", { name: "StepResponse consume mode" });
    expect(group.querySelector('[aria-checked="true"]')?.textContent).toBe("always");
  });

  it("Max reply count 接受 0，非法文本原样提交给服务端校验", () => {
    const onPatchStep = vi.fn();
    const step = autoReplyStep();
    render(<StepInspector draft={draftWith([step])} step={step} tab="basic" onTabChange={() => undefined}
      metadata={null} onPatchStep={onPatchStep} onRemoveStep={() => undefined} />);
    const input = screen.getByRole("textbox", { name: "max reply count" });
    fireEvent.change(input, { target: { value: "0" } });
    expect(onPatchStep).toHaveBeenLastCalledWith({ autoReply: { maxReplyCount: 0, content: "Ask again" } });
    fireEvent.change(input, { target: { value: "many" } });
    expect(onPatchStep).toHaveBeenLastCalledWith({ autoReply: { maxReplyCount: "many", content: "Ask again" } });
  });

  it("agent 步骤切成 auto reply：清理 agent 字段并初始化两个参数", () => {
    const onPatchStep = vi.fn();
    pickTypeOption(stepDraft("a"), "auto reply", onPatchStep);
    expect(onPatchStep).toHaveBeenCalledWith({
      type: "auto_reply",
      provider: undefined,
      agent: null,
      thoughtLevel: null,
      model: null,
      defaultValue: null,
      detector: undefined,
      autoReply: { maxReplyCount: 1, content: "" },
    });
  });

  it("sub_template 切成 auto reply：确认弹窗提交同一套参数初始化", () => {
    const onPatchStep = vi.fn();
    const step: StepDraft = { ...stepDraft("a"), type: "sub_template", provider: undefined, templateRef: "Child" };
    pickTypeOption(step, "auto reply", onPatchStep);
    fireEvent.click(screen.getByRole("button", { name: "Change type" }));
    expect(onPatchStep).toHaveBeenCalledWith({
      type: "auto_reply",
      autoReply: { maxReplyCount: 1, content: "" },
    });
  });

  it("auto reply 步骤的 consume 控件在 Basic 页签可编辑", () => {
    const patch = vi.fn();
    const step = { ...autoReplyStep(), stepResponseConsume: "once" as const };
    render(<StepInspector draft={draftWith([step])} step={step} tab="basic" onTabChange={() => undefined}
      metadata={null} onPatchStep={patch} onRemoveStep={() => undefined} />);
    const group = screen.getByRole("radiogroup", { name: "StepResponse consume mode" });
    expect(group.querySelector('[aria-checked="true"]')?.textContent).toBe("once");
    fireEvent.click(group.querySelectorAll("button")[0]);
    expect(patch).toHaveBeenCalledWith({ stepResponseConsume: "always" });
  });
});

describe("For each and item conversations", () => {
  it("shows the list selector and only the Basic tab for For each", () => {
    const plan = stepDraft("plan", [{ name: "todos", format: { type: "list", items: { type: "string" } }, updateMode: "overwrite" }]);
    const each: StepDraft = { ...stepDraft("each"), type: "for_each", provider: undefined, items: "todos" };
    render(<StepInspector draft={draftWith([plan, each])} step={each} tab="basic" metadata={null}
      onPatchStep={vi.fn()} onTabChange={vi.fn()} onRemoveStep={vi.fn()} />);
    expect(screen.getByText("Items")).toBeTruthy();
    expect(screen.getByText("Basic")).toBeTruthy();
    expect(screen.queryByText("Advanced")).toBeNull();
    expect(screen.queryByText("Provider")).toBeNull();
  });

  it("offers per-item conversation scope on agent steps", () => {
    const code = stepDraft("code");
    render(<StepInspector draft={draftWith([code])} step={code} tab="advanced" metadata={null}
      onPatchStep={vi.fn()} onTabChange={vi.fn()} onRemoveStep={vi.fn()} />);
    expect(screen.getByText("Conversation")).toBeTruthy();
    expect(screen.getByText("Per item")).toBeTruthy();
  });
});

// ---------- Providers 候选区（多 provider 顺序切换） ----------

// Import the section component and helpers directly (the exported surface
// used by the canvas preview pages as well).
import { ProvidersSection, reorderCandidates } from "./StepInspector";

const kimiEntry = { provider: "kimi", ok: true, agent: null, scope: { mode: "fixed", workdir: null }, duration_ms: null, agents: [{ id: "plan", name: "Plan", kind: "primary", description: "", source: "test" }], thought_levels: [], models: [] };
const codexEntry = { provider: "codex", ok: true, agent: null, scope: { mode: "fixed", workdir: null }, duration_ms: null, agents: [], thought_levels: [], models: [] };
const zcodeEntry = { provider: "zcode", ok: true, agent: null, scope: { mode: "fixed", workdir: null }, duration_ms: null, agents: [], thought_levels: [], models: [] };

describe("Providers 候选区（旧单候选格式）", () => {
  it("未声明列表时维持四个平铺字段 + Add provider 入口，不渲染候选卡片", () => {
    render(<ProvidersSection step={stepDraft("a")} metadata={null} onPatchStep={() => undefined} />);
    expect(screen.getByText("Provider")).toBeTruthy();
    expect(screen.getByText("Agent")).toBeTruthy();
    expect(screen.getByText("Thought")).toBeTruthy();
    expect(screen.getByText("Model")).toBeTruthy();
    expect(screen.queryByText(/Providers · /)).toBeNull();
    expect(screen.getByRole("button", { name: /Add provider/i })).toBeTruthy();
    // 候选行标记（default）只属于列表写法；单候选模式下没有候选卡片
    expect(document.querySelectorAll("[class*=providerDefault]")).toHaveLength(0);
  });

  it("点 Add provider 切换列表写法：第一行带走当前单字段的值，第二行留空", () => {
    const onPatchStep = vi.fn();
    const step = { ...stepDraft("a"), provider: "kimi", agent: "plan", thoughtLevel: "high", model: "m1" };
    render(<ProvidersSection step={step} metadata={null} onPatchStep={onPatchStep} />);
    fireEvent.click(screen.getByRole("button", { name: /Add provider/i }));
    expect(onPatchStep).toHaveBeenCalledWith({
      providers: [
        { provider: "kimi", agent: "plan", model: "m1", thoughtLevel: "high" },
        { provider: "" },
      ],
    });
  });
});

describe("Providers 候选区（列表写法）", () => {
  const listStep = (): StepDraft => ({
    ...stepDraft("a"),
    provider: undefined,
    agent: null,
    thoughtLevel: null,
    model: null,
    providers: [{ provider: "kimi", agent: "plan" }, { provider: "codex" }],
  });

  function setup(step: StepDraft, metadata: MetadataEnvelope | null = null) {
    const onPatchStep = vi.fn();
    render(<ProvidersSection step={step} metadata={metadata} onPatchStep={onPatchStep} />);
    return { onPatchStep };
  }

  function lastProviders(spy: ReturnType<typeof vi.fn>): Array<Record<string, unknown>> {
    const call = spy.mock.calls[spy.mock.calls.length - 1];
    return (call[0] as { providers: ProviderCandidate[] }).providers as unknown as Array<Record<string, unknown>>;
  }

  it("渲染区块标题、候选数、default 标记与每行的删除按钮", () => {
    setup(listStep());
    expect(screen.getByText("Providers · 2")).toBeTruthy();
    expect(document.querySelectorAll("[class*=providerDefault]")).toHaveLength(1);
    expect(screen.getByText("candidate 1")).toBeTruthy();
    expect(screen.getByText("candidate 2")).toBeTruthy();
    expect(screen.getAllByRole("button", { name: "remove candidate" })).toHaveLength(2);
  });

  it("换某行的 provider 只清空该行的 agent / thought / model，另一行不受影响", () => {
    const { onPatchStep } = setup(
      { ...listStep(), providers: [{ provider: "kimi", agent: "plan" }, { provider: "codex" }] },
      { generated_at: "2026-11-14T00:00:00Z", providers: [kimiEntry, codexEntry, zcodeEntry] },
    );
    // 每张候选卡 4 个下拉（Provider / Agent / Thought / Model）：第一张卡的
    // Provider 是第 1 个 combobox
    fireEvent.click(screen.getAllByRole("combobox")[0]);
    fireEvent.click(screen.getByRole("option", { name: "zcode" }));
    const rows = lastProviders(onPatchStep);
    // 清空以显式 null 落草稿（序列化会跳过 null，落盘 JSON 不带这些键）
    expect(rows[0]).toEqual({ provider: "zcode", agent: null, thoughtLevel: null, model: null });
    expect(rows[1]).toEqual({ provider: "codex" });
  });

  it("行删除把剩余候选写回 providers", () => {
    const { onPatchStep } = setup(listStep());
    fireEvent.click(screen.getAllByRole("button", { name: "remove candidate" })[0]);
    expect(lastProviders(onPatchStep)).toEqual([{ provider: "codex" }]);
  });

  it("Add provider 在列表写法下追加空候选行", () => {
    const { onPatchStep } = setup(listStep());
    fireEvent.click(screen.getByRole("button", { name: /Add provider/i }));
    expect(lastProviders(onPatchStep)).toEqual([
      { provider: "kimi", agent: "plan" },
      { provider: "codex" },
      { provider: "" },
    ]);
  });

  it("拖拽中的行带浮起态类（providerDragging），dragEnd 后移除", () => {
    setup(listStep());
    const grip = document.querySelectorAll("[class*=providerGrip]")[0];
    fireEvent.dragStart(grip, { dataTransfer: { effectAllowed: "", setData: () => undefined } });
    expect(document.querySelectorAll("[class*=providerDragging]")).toHaveLength(1);
    fireEvent.dragEnd(grip);
    expect(document.querySelectorAll("[class*=providerDragging]")).toHaveLength(0);
  });

  it("reorderCandidates 纯函数：拖拽调换优先级，越界原样返回", () => {
    const rows = [{ provider: "a" }, { provider: "b" }, { provider: "c" }];
    expect(reorderCandidates(rows, 0, 2).map((row) => row.provider)).toEqual(["b", "c", "a"]);
    expect(reorderCandidates(rows, 1, 1)).toBe(rows);
    expect(reorderCandidates(rows, -1, 0)).toBe(rows);
    expect(reorderCandidates(rows, 0, 9)).toBe(rows);
  });
});

// 两段式补充输入（Issue #219）：human 步骤声明了 enum 条目时，Basic 出
// Follow-up input 勾选区（chips 取值域 = 第一个 enum 条目）+ Follow-up prompt
// 输入框；无 enum 条目的纯文本 human 步骤不渲染该区。
describe("human per-option follow-up prompts", () => {
  const enumOutput: OutputEntry = {
    name: "decision",
    format: { type: "enum", values: ["通过", "驳回"] },
    updateMode: "overwrite",
  };

  it("enables a prompt for one enum value", () => {
    const onPatchStep = vi.fn();
    render(
      <BasicTab
        draft={draftWith([humanDraft("gate", [enumOutput])])}
        step={humanDraft("gate", [enumOutput])}
        isHuman
        metadata={null}
        onPatchStep={onPatchStep}
      />,
    );
    expect(screen.getByText("Follow-up prompts")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "驳回" }));
    expect(onPatchStep).toHaveBeenCalledWith({ inputPrompts: { "驳回": "" } });
  });

  it("disables only the selected value", () => {
    const onPatchStep = vi.fn();
    const step = { ...humanDraft("gate", [enumOutput]), inputPrompts: { "通过": "通过理由", "驳回": "驳回理由" } };
    render(
      <BasicTab draft={draftWith([step])} step={step} isHuman metadata={null} onPatchStep={onPatchStep} />,
    );
    fireEvent.click(screen.getByRole("button", { name: "驳回" }));
    expect(onPatchStep).toHaveBeenCalledWith({ inputPrompts: { "通过": "通过理由" } });
  });

  it("updates the prompt belonging to one value", () => {
    const onPatchStep = vi.fn();
    const step = { ...humanDraft("gate", [enumOutput]), inputPrompts: { "驳回": "请补充意见" } };
    render(
      <BasicTab draft={draftWith([step])} step={step} isHuman metadata={null} onPatchStep={onPatchStep} />,
    );
    const input = screen.getByLabelText("follow-up prompt for 驳回") as HTMLInputElement;
    expect(input.value).toBe("请补充意见");
    fireEvent.change(input, { target: { value: "请写下驳回理由" } });
    expect(onPatchStep).toHaveBeenCalledWith({ inputPrompts: { "驳回": "请写下驳回理由" } });
  });

  it("无 enum 条目的纯文本 human 步骤不渲染该区（没有可标记的值）", () => {
    render(
      <BasicTab
        draft={draftWith([humanDraft("note")])}
        step={humanDraft("note")}
        isHuman
        metadata={null}
        onPatchStep={() => undefined}
      />,
    );
    expect(screen.queryByText("Follow-up input")).toBeNull();
    expect(screen.queryByText("Follow-up prompt")).toBeNull();
  });
});

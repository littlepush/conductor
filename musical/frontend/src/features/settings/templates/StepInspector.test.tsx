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



describe("StepInspector tab (Routes delete,Issue #110)", () => {
  it("tab=routes of old state Basic, do not render Routes tab and", () => {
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

    expect(screen.getByText("Step Info")).toBeTruthy();
    expect(screen.getByText("Delete step")).toBeTruthy();
    expect(screen.getByText("Basic")).toBeTruthy();
    expect(screen.queryByText("Routes")).toBeNull();
    expect(screen.queryByText("Transitions out · 1")).toBeNull();
  });

  it("only render agent step of Basic / I/O / Advanced", () => {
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




describe("step submit (Issue #165)", () => {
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

  it("input submit rename ()", () => {
    const { onPatchStep, input } = setup();
    fireEvent.change(input, { target: { value: "design" } });
    fireEvent.change(input, { target: { value: "design_" } });
    expect(onPatchStep).not.toHaveBeenCalled();
  });

  it("and other step duplicate name when during field,blur / Enter submit", () => {
    const { onPatchStep, input } = setup();
    fireEvent.change(input, { target: { value: "design" } });

    expect(document.body.textContent).toContain("duplicate step id");
    fireEvent.blur(input);
    expect(onPatchStep).not.toHaveBeenCalled();
    fireEvent.change(input, { target: { value: "design" } });
    fireEvent.keyDown(input, { key: "Enter" });
    expect(onPatchStep).not.toHaveBeenCalled();
  });

  it("valid new blur / Enter when submit", () => {
    const { onPatchStep, input } = setup();
    fireEvent.change(input, { target: { value: "design_loop_detect" } });
    fireEvent.blur(input);
    expect(onPatchStep).toHaveBeenCalledWith({ id: "design_loop_detect" });
  });
});

describe("IoTab(v4 built-in item and)", () => {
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

  it("agent step:Outputs StepResponse only without / delete entry point", () => {
    render(<IoTab draft={draftWith([stepDraft("a"), stepDraft("b")])} step={stepDraft("a")} isHuman={false} onPatchStep={() => undefined} />);
    expect(screen.getByText("StepResponse")).toBeTruthy();
    expect(screen.getByText("builtin")).toBeTruthy();

    expect(screen.queryByLabelText("output entry name")).toBeNull();
    expect(screen.queryByLabelText("remove entry")).toBeNull();
  });

  it("human step: also show StepResponse,Outputs title enum only", () => {
    render(<IoTab draft={draftWith([humanDraft("h"), stepDraft("b")])} step={humanDraft("h")} isHuman onPatchStep={() => undefined} />);
    expect(screen.getByText("StepResponse")).toBeTruthy();
    expect(screen.getByText("Outputs · enum only")).toBeTruthy();
  });

  it("Format under without origin option;Add output default create enum", () => {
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

  it("Via (v4 delete)", () => {
    render(
      <IoTab
        draft={draftWith([stepDraft("a", [{ name: "verdict", format: { type: "enum", values: ["approve"] }, updateMode: "overwrite" }]), stepDraft("b")])}
        step={stepDraft("a")}
        isHuman={false}
        onPatchStep={() => undefined}
      />,
    );
    expect(screen.queryByText("Via")).toBeNull();
    expect(screen.queryByText("formatter job")).toBeNull();
    expect(screen.queryByText("llm endpoint")).toBeNull();
  });



  it("Instruction input with value, input and clear update format", () => {
    const onPatchStep = vi.fn();
    const step = stepDraft("a", [
      { name: "todos", format: { type: "list", items: { type: "string" }, instruction: "extract every task list item" }, updateMode: "overwrite" },
    ]);
    render(<IoTab draft={draftWith([step, stepDraft("b")])} step={step} isHuman={false} onPatchStep={onPatchStep} />);
    const input = screen.getByLabelText("output entry format instruction") as HTMLInputElement;
    expect(input.value).toBe("extract every task list item");
    fireEvent.change(input, { target: { value: "each item only preserve pine ocean rain dune description" } });
    expect(onPatchStage(onPatchStep).outputs[0].format.instruction).toBe("each item only preserve pine ocean rain dune description");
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

  it("human step Instruction", () => {
    const human = humanDraft("h", [{ name: "verdict", format: { type: "enum", values: ["approve"] }, updateMode: "overwrite" }]);
    render(<IoTab draft={draftWith([human, stepDraft("b")])} step={human} isHuman onPatchStep={() => undefined} />);
    expect(screen.queryByText("Instruction")).toBeNull();
    expect(screen.queryByLabelText("output entry format instruction")).toBeNull();
  });
});


function onPatchStage(spy: ReturnType<typeof vi.fn>): { outputs: OutputEntry[] } {
  const call = spy.mock.calls[spy.mock.calls.length - 1];
  return call[0] as { outputs: OutputEntry[] };
}





describe("Type agent dedicated (Issue #176)", () => {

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

    const typeTrigger = screen.getAllByRole("combobox")[0];
    fireEvent.click(typeTrigger);
    fireEvent.click(screen.getByRole("option", { name: optionLabel }));
  }

  it("agent step switch to human:provider belongs to undefined,agent/thoughtLevel/model belongs to null", () => {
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

  it("human step switch back agent:provider belongs to empty string (= default provider)", () => {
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

  it("agent step switch to loop detector: also thorn,detector watch/limit", () => {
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

  it("detector switch to human:detector preserve (serialize only for detector write watch/limit,)", () => {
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



describe("auto reply step (Issue #276)", () => {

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

  it("only with Basic tab, and Consume", () => {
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

  it("Max reply count 0, invalid text unchanged submit give server validate", () => {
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

  it("agent step switch to auto reply: agent", () => {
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

  it("sub_template switch to auto reply: confirm modal submit", () => {
    const onPatchStep = vi.fn();
    const step: StepDraft = { ...stepDraft("a"), type: "sub_template", provider: undefined, templateRef: "Child" };
    pickTypeOption(step, "auto reply", onPatchStep);
    fireEvent.click(screen.getByRole("button", { name: "Change type" }));
    expect(onPatchStep).toHaveBeenCalledWith({
      type: "auto_reply",
      autoReply: { maxReplyCount: 1, content: "" },
    });
  });

  it("auto reply step of consume Basic", () => {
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



// Import the section component and helpers directly (the exported surface
// used by the canvas preview pages as well).
import { ProvidersSection, reorderCandidates } from "./StepInspector";

const kimiEntry = { provider: "kimi", ok: true, agent: null, scope: { mode: "fixed", workdir: null }, duration_ms: null, agents: [{ id: "plan", name: "Plan", kind: "primary", description: "", source: "test" }], thought_levels: [], models: [] };
const codexEntry = { provider: "codex", ok: true, agent: null, scope: { mode: "fixed", workdir: null }, duration_ms: null, agents: [], thought_levels: [], models: [] };
const zcodeEntry = { provider: "zcode", ok: true, agent: null, scope: { mode: "fixed", workdir: null }, duration_ms: null, agents: [], thought_levels: [], models: [] };

describe("Providers (old)", () => {
  it("list when + Add provider entry point", () => {
    render(<ProvidersSection step={stepDraft("a")} metadata={null} onPatchStep={() => undefined} />);
    expect(screen.getByText("Provider")).toBeTruthy();
    expect(screen.getByText("Agent")).toBeTruthy();
    expect(screen.getByText("Thought")).toBeTruthy();
    expect(screen.getByText("Model")).toBeTruthy();
    expect(screen.queryByText(/Providers · /)).toBeNull();
    expect(screen.getByRole("button", { name: /Add provider/i })).toBeTruthy();

    expect(document.querySelectorAll("[class*=providerDefault]")).toHaveLength(0);
  });

  it("Add provider switch list current single empty", () => {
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

describe("Providers (list)", () => {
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

  it("title, thorn,default mark and delete button", () => {
    setup(listStep());
    expect(screen.getByText("Providers · 2")).toBeTruthy();
    expect(document.querySelectorAll("[class*=providerDefault]")).toHaveLength(1);
    expect(screen.getByText("candidate 1")).toBeTruthy();
    expect(screen.getByText("candidate 2")).toBeTruthy();
    expect(screen.getAllByRole("button", { name: "remove candidate" })).toHaveLength(2);
  });

  it("provider only clear agent / thought / model", () => {
    const { onPatchStep } = setup(
      { ...listStep(), providers: [{ provider: "kimi", agent: "plan" }, { provider: "codex" }] },
      { generated_at: "2026-11-14T00:00:00Z", providers: [kimiEntry, codexEntry, zcodeEntry] },
    );


    fireEvent.click(screen.getAllByRole("combobox")[0]);
    fireEvent.click(screen.getByRole("option", { name: "zcode" }));
    const rows = lastProviders(onPatchStep);

    expect(rows[0]).toEqual({ provider: "zcode", agent: null, thoughtLevel: null, model: null });
    expect(rows[1]).toEqual({ provider: "codex" });
  });

  it("delete providers", () => {
    const { onPatchStep } = setup(listStep());
    fireEvent.click(screen.getAllByRole("button", { name: "remove candidate" })[0]);
    expect(lastProviders(onPatchStep)).toEqual([{ provider: "codex" }]);
  });

  it("Add provider in list under empty", () => {
    const { onPatchStep } = setup(listStep());
    fireEvent.click(screen.getByRole("button", { name: /Add provider/i }));
    expect(lastProviders(onPatchStep)).toEqual([
      { provider: "kimi", agent: "plan" },
      { provider: "codex" },
      { provider: "" },
    ]);
  });

  it("during (providerDragging),dragEnd after remove", () => {
    setup(listStep());
    const grip = document.querySelectorAll("[class*=providerGrip]")[0];
    fireEvent.dragStart(grip, { dataTransfer: { effectAllowed: "", setData: () => undefined } });
    expect(document.querySelectorAll("[class*=providerDragging]")).toHaveLength(1);
    fireEvent.dragEnd(grip);
    expect(document.querySelectorAll("[class*=providerDragging]")).toHaveLength(0);
  });

  it("reorderCandidates unchanged return", () => {
    const rows = [{ provider: "a" }, { provider: "b" }, { provider: "c" }];
    expect(reorderCandidates(rows, 0, 2).map((row) => row.provider)).toEqual(["b", "c", "a"]);
    expect(reorderCandidates(rows, 1, 1)).toBe(rows);
    expect(reorderCandidates(rows, -1, 0)).toBe(rows);
    expect(reorderCandidates(rows, 0, 9)).toBe(rows);
  });
});




describe("human per-option follow-up prompts", () => {
  const enumOutput: OutputEntry = {
    name: "decision",
    format: { type: "enum", values: ["approve", "reject"] },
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
    fireEvent.click(screen.getByRole("button", { name: "reject" }));
    expect(onPatchStep).toHaveBeenCalledWith({ inputPrompts: { "reject": "" } });
  });

  it("disables only the selected value", () => {
    const onPatchStep = vi.fn();
    const step = { ...humanDraft("gate", [enumOutput]), inputPrompts: { "approve": "approve pine meadow leaf ash", "reject": "reject pine meadow leaf ash" } };
    render(
      <BasicTab draft={draftWith([step])} step={step} isHuman metadata={null} onPatchStep={onPatchStep} />,
    );
    fireEvent.click(screen.getByRole("button", { name: "reject" }));
    expect(onPatchStep).toHaveBeenCalledWith({ inputPrompts: { "approve": "approve pine meadow leaf ash" } });
  });

  it("updates the prompt belonging to one value", () => {
    const onPatchStep = vi.fn();
    const step = { ...humanDraft("gate", [enumOutput]), inputPrompts: { "reject": "please mist bay shore wind" } };
    render(
      <BasicTab draft={draftWith([step])} step={step} isHuman metadata={null} onPatchStep={onPatchStep} />,
    );
    const input = screen.getByLabelText("follow-up prompt for reject") as HTMLInputElement;
    expect(input.value).toBe("please mist bay shore wind");
    fireEvent.change(input, { target: { value: "please write under reject pine meadow leaf ash" } });
    expect(onPatchStep).toHaveBeenCalledWith({ inputPrompts: { "reject": "please write under reject pine meadow leaf ash" } });
  });

  it("without enum text human step (with)", () => {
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

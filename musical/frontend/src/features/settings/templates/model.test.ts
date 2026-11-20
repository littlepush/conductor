import { describe, expect, it } from "vitest";

import {
  acceptsOutgoingRule,
  autoLayout,
  branchEdgeLabel,
  builtinArtifactOptions,
  builtinLabelOf,
  builtinResponseKey,
  END_NODE_ID,
  newStepDraft,
  newTemplateDraft,
  nextStepName,
  operatorsForSignal,
  parseLosslessNumber,
  parseTemplateBody,
  renameTemplateStep,
  patchStepDraft,
  patchProviderCandidate,
  serializeTemplateDraft,
  signalEntries,
  stepTargets,
  type BranchDraft,
  type TemplateDraft,
  stepTargetLine,
} from "./model";
import { firstIssue } from "./useTemplateValidation";

// v4（#151）：路由单表挂在步骤上，when 三形态（true / otherwise / 原子合取）。
// 素材对齐 templates.md §10 的 dev-pipeline 新形态。
const DEV_PIPELINE_BODY = {
  name: "dev-pipeline",
  entry: "archer",
  final_response: { artifact: "plan" },
  formatter: { provider: "opencode" },
  steps: {
    archer: {
      provider: "opencode",
      agent: "archer",
      config: "请完成方案设计",
      outputs: [{ name: "plan", format: { type: "string" }, update_mode: "overwrite" }],
      routing: [{ when: true, to: "clara_review" }],
    },
    clara_review: {
      provider: "opencode",
      agent: "clara",
      extra_inputs: ["plan"],
      config: "请审阅该方案",
      outputs: [{ name: "verdict", format: { type: "enum", values: ["通过", "需修改", "需人工确认"] } }],
      routing: [
        { when: [{ output: "verdict", op: "match", value: "需修改" }], to: "archer" },
        { when: [{ output: "verdict", op: "match", value: "通过" }], to: "cody" },
        { when: [{ output: "verdict", op: "match", value: "需人工确认" }], to: "manual_review" },
      ],
    },
    cody: {
      provider: "opencode",
      agent: "cody",
      extra_inputs: ["plan"],
      config: "按方案实施开发",
      routing: [{ when: true, to: "clara_code_review" }],
    },
    clara_code_review: {
      provider: "opencode",
      agent: "clara",
      config: "review 当前分支",
      outputs: [{ name: "code_verdict", format: { type: "enum", values: ["通过", "需修改", "需人工确认"] } }],
      routing: [
        { when: [{ output: "code_verdict", op: "match", value: "需修改" }], to: "cody" },
        { when: [{ output: "code_verdict", op: "match", value: "通过" }], to: "saber" },
        { when: "otherwise", to: "manual_review" },
      ],
    },
    saber: {
      provider: "opencode",
      agent: "saber",
      config: "完成分支提交与 MR 流程",
      outputs: [{ name: "delivery_report", format: { type: "string" } }],
      routing: [{ when: true, to: "verify" }],
    },
    verify: {
      provider: "opencode",
      agent: "saber",
      config: "执行最终验证",
      outputs: [{ name: "final_verdict", format: { type: "enum", values: ["通过", "不通过"] } }],
      routing: [
        { when: [{ output: "final_verdict", op: "match", value: "通过" }], to: "end" },
        { when: [{ output: "final_verdict", op: "match", value: "不通过" }], to: "manual_review" },
      ],
    },
    manual_review: {
      provider: "opencode",
      agent: "saber",
      extra_inputs: ["plan"],
      config: "汇总进展",
      routing: [{ when: true, to: "end" }],
    },
  },
};

function parseDevPipeline(): TemplateDraft {
  return parseTemplateBody(DEV_PIPELINE_BODY);
}

describe("parseTemplateBody", () => {
  it("保留 for_each 的列表、路由与按项对话设置", () => {
    const body = {
      name: "items", entry: "plan", steps: {
        plan: { config: "plan", outputs: [{ name: "todos", format: { type: "list", items: { type: "string" } } }], routing: [{ when: true, to: "each" }] },
        each: { type: "for_each", items: "todos", routing: [
          { when: [{ output: "has_item", op: "match", value: true }], to: "code" },
          { when: [{ output: "has_item", op: "match", value: false }], to: "end" },
        ] },
        code: { config: "code", extra_inputs: ["each.item"], conversation_scope: "item", routing: [{ when: true, to: "each" }] },
      },
    };
    const draft = parseTemplateBody(body);
    expect(draft.steps[1].type).toBe("for_each");
    expect(draft.steps[1].items).toBe("todos");
    expect(signalEntries(draft.steps[1]).map((entry) => entry.name)).toEqual(["has_item"]);
    expect(draft.steps[2].conversationScope).toBe("item");
    expect(builtinArtifactOptions(draft.steps).map((entry) => entry.key)).toContain("each.item");
    const saved = serializeTemplateDraft(draft);
    const savedSteps = saved.steps as Record<string, Record<string, unknown>>;
    expect(savedSteps.each.items).toBe("todos");
    expect(savedSteps.code.conversation_scope).toBe("item");
  });
  it("解析 dev-pipeline：步骤 / 步骤级规则表 / 模板级字段齐全", () => {
    const draft = parseDevPipeline();
    expect(draft.name).toBe("dev-pipeline");
    expect(draft.entry).toBe("archer");
    expect(draft.steps.map((step) => step.id)).toEqual([
      "archer",
      "clara_review",
      "cody",
      "clara_code_review",
      "saber",
      "verify",
      "manual_review",
    ]);
    const claraReview = draft.steps.find((step) => step.id === "clara_review");
    expect(claraReview?.routing).toHaveLength(3);
    expect(claraReview?.routing[0].when).toEqual({
      kind: "conditions",
      atoms: [{ output: "verdict", op: "match", value: "需修改", values: [] }],
    });
    expect(claraReview?.routing[0].to).toEqual({ kind: "steps", ids: ["archer"] });
    expect(draft.finalResponse).toEqual({ kind: "artifact", key: "plan" });
    expect(draft.formatter).toEqual({ provider: "opencode", agent: null });
  });

  it("v4 已废除字段不进草稿也不回写（deliverables / 顶层 transitions）", () => {
    const draft = parseTemplateBody({ ...DEV_PIPELINE_BODY, deliverables: ["plan"] });
    expect("deliverables" in draft).toBe(false);
    const body = serializeTemplateDraft(draft);
    expect("deliverables" in body).toBe(false);
    expect("transitions" in body).toBe(false);
  });

  it("human 步骤与终态目标：to end 解析为 end", () => {
    const draft = parseTemplateBody({
      name: "free-judge",
      entry: "note",
      steps: {
        note: { type: "human", config: "请写明诉求", routing: [{ when: true, to: "judge" }] },
        judge: {
          provider: "opencode",
          config: "判断",
          outputs: [{ name: "verdict", format: { type: "enum", values: ["通过", "需修改"] } }],
          routing: [{ when: [{ output: "verdict", op: "match", value: "通过" }], to: "end" }],
        },
      },
    });
    expect(draft.steps[0].type).toBe("human");
    expect(draft.steps[0].routing[0].to).toEqual({ kind: "steps", ids: ["judge"] });
    expect(draft.steps[1].routing[0].to).toEqual({ kind: "end" });
  });

  it("when 三形态与多值操作数：true / otherwise / 原子合取 / in / contains / contains_any", () => {
    const draft = parseTemplateBody({
      name: "ops",
      entry: "a",
      steps: {
        a: {
          provider: "p",
          config: "x",
          outputs: [
            { name: "v", format: { type: "enum", values: ["通过", "需修改"] } },
            { name: "tags", format: { type: "list", items: { type: "string" } } },
          ],
          routing: [
            { when: [{ output: "v", op: "in", values: ["通过", "需修改"] }], to: "end", continue: true },
            { when: [{ output: "tags", op: "contains", value: "风险" }, { output: "v", op: "match", value: "通过" }], to: "b" },
            { when: [{ output: "tags", op: "contains_any", values: ["风险", "安全"] }], to: "end" },
            { when: "otherwise", to: "end" },
          ],
        },
        b: { provider: "p", config: "y", routing: [{ when: true, to: "end" }] },
      },
    });
    const routing = draft.steps[0].routing;
    expect(routing[0].when).toEqual({
      kind: "conditions",
      atoms: [{ output: "v", op: "in", value: "", values: ["通过", "需修改"] }],
    });
    expect(routing[0].continue).toBe(true);
    expect(routing[1].when).toEqual({
      kind: "conditions",
      atoms: [
        { output: "tags", op: "contains", value: "风险", values: [] },
        { output: "v", op: "match", value: "通过", values: [] },
      ],
    });
    expect(routing[2].when).toEqual({
      kind: "conditions",
      atoms: [{ output: "tags", op: "contains_any", value: "", values: ["风险", "安全"] }],
    });
    expect(routing[3].when).toEqual({ kind: "otherwise" });
    expect(draft.steps[1].routing[0].when).toEqual({ kind: "true" });
  });

  it("reset 声明往返：reset=true 解析进编辑稿，序列化回请求体（Issue #158）", () => {
    const draft = parseTemplateBody({
      name: "reset-demo",
      entry: "a",
      steps: {
        a: { provider: "p", config: "x", routing: [{ when: "otherwise", to: "a", reset: true }] },
      },
    });
    expect(draft.steps[0].routing[0].reset).toBe(true);
    const body = serializeTemplateDraft(draft);
    const steps = body.steps as Record<string, Record<string, unknown>>;
    const record = (steps.a.routing as Record<string, unknown>[])[0];
    expect(record.reset).toBe(true);
    // 未声明的规则不带 reset 键
    const draft2 = parseTemplateBody({
      name: "reset-demo",
      entry: "a",
      steps: { a: { provider: "p", config: "x", routing: [{ when: "otherwise", to: "a" }] } },
    });
    const body2 = serializeTemplateDraft(draft2);
    const steps2 = body2.steps as Record<string, Record<string, unknown>>;
    expect("reset" in (steps2.a.routing as Record<string, unknown>[])[0]).toBe(false);
  });

  it("detector 的布尔条件：loop=true / loop=false 解析为文本编辑稿", () => {
    const draft = parseTemplateBody({
      name: "loop",
      entry: "review",
      steps: {
        review: { provider: "p", config: "审查" },
        loop_check: {
          type: "loop_count_detector",
          watch: "review",
          limit: 3,
          routing: [
            { when: [{ output: "loop", op: "match", value: false }], to: "review" },
            { when: [{ output: "loop", op: "match", value: true }], to: "human_confirm" },
          ],
        },
        human_confirm: { type: "human", config: "确认" },
      },
    });
    const check = draft.steps.find((step) => step.id === "loop_check")!;
    expect(check.type).toBe("loop_count_detector");
    expect(check.detector).toEqual({ watch: "review", limit: 3 });
    expect(check.outputs).toEqual([]);
    expect(check.routing[0].when).toEqual({
      kind: "conditions",
      atoms: [{ output: "loop", op: "match", value: "false", values: [] }],
    });
  });
});

describe("serializeTemplateDraft", () => {
  it("往返一致：解析 → 序列化的 body 与原 body 语义等价", () => {
    const draft = parseDevPipeline();
    const body = serializeTemplateDraft(draft);
    expect(body.name).toBe("dev-pipeline");
    expect(body.entry).toBe("archer");
    expect(body.final_response).toEqual({ artifact: "plan" }); // 人工旁路下 delivery_report 不可达（见 fixture 注释）
    expect(body.formatter).toEqual({ provider: "opencode" });
    const steps = body.steps as Record<string, Record<string, unknown>>;
    expect(steps.archer.routing).toEqual([{ when: true, to: "clara_review" }]);
    expect(steps.archer.outputs).toEqual([{ name: "plan", format: { type: "string" }, update_mode: "overwrite" }]); // overwrite 是缺省值，不落盘
    expect(steps.clara_review.routing).toEqual([
      { when: [{ output: "verdict", op: "match", value: "需修改" }], to: "archer" },
      { when: [{ output: "verdict", op: "match", value: "通过" }], to: "cody" },
      { when: [{ output: "verdict", op: "match", value: "需人工确认" }], to: "manual_review" },
    ]);
    expect(steps.verify.routing).toEqual([
      { when: [{ output: "final_verdict", op: "match", value: "通过" }], to: "end" },
      { when: [{ output: "final_verdict", op: "match", value: "不通过" }], to: "manual_review" },
    ]);
  });

  it("空 provider 省略不发送（无 provider 元数据的新服务端上新建步骤的形态）", () => {
    const draft = parseTemplateBody({
      name: "bare",
      entry: "a",
      steps: {
        a: { config: "做事", routing: [{ when: true, to: "end" }] },
        b: { provider: "opencode", config: "辅助" },
      },
    });
    const body = serializeTemplateDraft(draft);
    const steps = body.steps as Record<string, Record<string, unknown>>;
    expect("provider" in steps.a).toBe(false);
    expect(steps.b.provider).toBe("opencode");
  });

  it("human / detector 步骤不发送 provider/agent/thought_level/model（Issue #176：切类型残留不进模板体）", () => {
    // 模拟「agent 步骤切成 human」后的残留形态：草稿里 provider 仍是建步时的默认值
    const draft = newTemplateDraft();
    const humanStep = newStepDraft("confirm", "agent", "opencode");
    Object.assign(humanStep, { type: "human" as const, agent: "stale", thoughtLevel: "high", model: "stale-model" });
    const detectorStep = newStepDraft("count", "agent", "opencode");
    Object.assign(detectorStep, { type: "loop_count_detector" as const, detector: { watch: "confirm", limit: 3 } });
    draft.name = "typed";
    draft.entry = "confirm";
    draft.steps = [humanStep, detectorStep, newStepDraft("plain", "agent", "opencode")];
    const body = serializeTemplateDraft(draft);
    const steps = body.steps as Record<string, Record<string, unknown>>;
    for (const key of ["provider", "agent", "thought_level", "model"]) {
      expect(key in steps.confirm).toBe(false);
      expect(key in steps.count).toBe(false);
    }
    expect(steps.confirm.type).toBe("human");
    expect(steps.count.type).toBe("loop_count_detector");
    // agent 步骤不受影响：provider 正常落盘
    expect(steps.plain.provider).toBe("opencode");
  });

  it("条件操作数按条目类型落成 JSON 类型值（boolean / number）", () => {
    const body = {
      name: "typed",
      entry: "a",
      steps: {
        a: {
          type: "loop_count_detector",
          watch: "review",
          limit: 2,
          routing: [
            { when: [{ output: "loop", op: "match", value: true }], to: "review" },
            { when: [{ output: "loop", op: "match", value: false }], to: "end" },
          ],
        },
        review: {
          provider: "p",
          config: "x",
          outputs: [{ name: "score", format: { type: "number" } }],
          routing: [
            { when: [{ output: "score", op: "match", value: 3 }], to: "end" },
            { when: [{ output: "score", op: "in", values: [1, 2] }], to: "a" },
          ],
        },
      },
    };
    const serialized = serializeTemplateDraft(parseTemplateBody(body));
    const steps = serialized.steps as Record<string, { routing: { when: unknown }[] }>;
    expect(steps.a.routing[0].when).toEqual([{ output: "loop", op: "match", value: true }]);
    expect(steps.a.routing[1].when).toEqual([{ output: "loop", op: "match", value: false }]);
    expect(steps.review.routing[0].when).toEqual([{ output: "score", op: "match", value: 3 }]);
    expect(steps.review.routing[1].when).toEqual([{ output: "score", op: "in", values: [1, 2] }]);
  });

  it("空文本的 number 操作数不静默变 0：原样保留交给服务端校验点名", () => {
    const draft = newTemplateDraft();
    draft.name = "empty-number";
    draft.entry = "a";
    draft.steps.push({
      id: "a",
      type: "agent",
      provider: "p",
      config: "x",
      extraInputs: [],
      extraInputTitles: {},
      outputs: [{ name: "score", format: { type: "number" }, updateMode: "overwrite" }],
      routing: [
        {
          id: "b1",
          when: { kind: "conditions", atoms: [{ output: "score", op: "match", value: "", values: [] }] },
          to: { kind: "end" },
        },
      ],
      extra: {},
    });
    const body = serializeTemplateDraft(draft);
    const steps = body.steps as Record<string, { routing: { when: { value: unknown }[] }[] }>;
    expect(steps.a.routing[0].when[0].value).toBe("");
  });

  it("无法无损表示的 number 操作数保留原文", () => {
    expect(parseLosslessNumber("9007199254740993")).toBe("9007199254740993");
    expect(parseLosslessNumber("9007199254740992")).toBe(9007199254740992);
    expect(parseLosslessNumber("0.100000000000000005")).toBe("0.100000000000000005");
    expect(parseLosslessNumber("1.0")).toBe(1);
  });

  it("loop_count_detector 序列化：扁平 watch/limit 落盘，不写 config 与 outputs", () => {
    const draft = newTemplateDraft();
    draft.name = "loop";
    draft.entry = "review";
    draft.steps.push({ id: "review", type: "agent", provider: "p", config: "审查", extraInputs: [], extraInputTitles: {}, routing: [], outputs: [], extra: {} });
    const check = newStepDraft("loop_check", "loop_count_detector", undefined);
    check.detector = { watch: "review", limit: 3 };
    draft.steps.push(check);
    const body = serializeTemplateDraft(draft);
    const steps = body.steps as Record<string, Record<string, unknown>>;
    expect(steps.loop_check.type).toBe("loop_count_detector");
    expect(steps.loop_check.watch).toBe("review");
    expect(steps.loop_check.limit).toBe(3);
    expect("config" in steps.loop_check).toBe(false);
    expect("outputs" in steps.loop_check).toBe(false);
  });

  it("步骤级 model：声明时落盘、null 缺省不落盘（Issue #79）", () => {
    const body = {
      name: "with-model",
      entry: "a",
      steps: {
        a: { provider: "p", config: "x", model: "acme/big" },
        b: { provider: "p", config: "y" },
        h: { type: "human", config: "等人工" },
      },
    };
    const draft = parseTemplateBody(body);
    expect(draft.steps.find((step) => step.id === "a")?.model).toBe("acme/big");
    expect(draft.steps.find((step) => step.id === "b")?.model).toBe(null);
    const roundTripped = serializeTemplateDraft(draft);
    const steps = roundTripped.steps as Record<string, Record<string, unknown>>;
    expect(steps.a.model).toBe("acme/big");
    expect(steps.b.model).toBeUndefined();
    expect(steps.h.model).toBeUndefined();
  });

  it("编辑器暴露的 format.instruction 与未知扩展键往返保留；清空后不写键", () => {
    const body = {
      name: "keep",
      entry: "a",
      custom_top: "stay",
      steps: {
        a: {
          provider: "p",
          config: "x",
          outputs: [{ name: "out", format: { type: "string", max_length: 100, instruction: "调用 API 取证" } }],
          unknown_step_field: 42,
        },
      },
    };
    const draft = parseTemplateBody(body);
    const roundTripped = serializeTemplateDraft(draft);
    expect(roundTripped.custom_top).toBe("stay");
    const steps = roundTripped.steps as Record<string, Record<string, unknown>>;
    expect(steps.a.unknown_step_field).toBe(42);
    const entry = steps.a.outputs as { format: Record<string, unknown> }[];
    expect(entry[0].format.instruction).toBe("调用 API 取证");
    expect(entry[0].format.max_length).toBe(100);
    // 编辑器清空 instruction（置 undefined）后序列化不写该键
    const target = draft.steps.find((step) => step.id === "a")!;
    target.outputs[0].format = { ...target.outputs[0].format, instruction: undefined };
    const cleared = serializeTemplateDraft(draft);
    const clearedSteps = cleared.steps as Record<string, { outputs: { format: Record<string, unknown> }[] }>;
    expect(clearedSteps.a.outputs[0].format.instruction).toBeUndefined();
    expect("instruction" in clearedSteps.a.outputs[0].format).toBe(false);
  });
});

describe("signalEntries / operatorsForSignal（条件词汇表）", () => {
  it("声明条目按类型列词；object 条目与内置 step_response 不做条件", () => {
    const draft = parseDevPipeline();
    const clara = draft.steps.find((step) => step.id === "clara_review")!;
    expect(signalEntries(clara)).toEqual([
      { name: "verdict", kind: "enum", enumValues: ["通过", "需修改", "需人工确认"] },
    ]);
    const archer = draft.steps.find((step) => step.id === "archer")!;
    expect(signalEntries(archer).map((signal) => signal.name)).toEqual(["plan"]);
  });

  it("detector 只列内置 loop（boolean）", () => {
    const draft = parseTemplateBody({
      name: "loop",
      entry: "review",
      steps: {
        review: { provider: "p", config: "审查" },
        loop_check: { type: "loop_count_detector", watch: "review", limit: 3 },
      },
    });
    expect(signalEntries(draft.steps[1])).toEqual([{ name: "loop", kind: "boolean", enumValues: null }]);
  });

  it("操作符按条目类型：enum/标量 → match/in；list → contains/contains_any", () => {
    expect(operatorsForSignal("enum")).toEqual(["match", "in"]);
    expect(operatorsForSignal("number")).toEqual(["match", "in"]);
    expect(operatorsForSignal("boolean")).toEqual(["match", "in"]);
    expect(operatorsForSignal("string")).toEqual(["match", "in"]);
    expect(operatorsForSignal("list")).toEqual(["contains", "contains_any"]);
  });

  it("serializes list operands with the declared element type", () => {
    const draft = parseTemplateBody({
      name: "lists",
      entry: "a",
      steps: {
        a: {
          provider: "fake",
          config: "Route",
          outputs: [
            { name: "numbers", format: { type: "list", items: { type: "number" } } },
            { name: "flags", format: { type: "list", items: { type: "boolean" } } },
          ],
          routing: [
            {
              when: [
                { output: "numbers", op: "contains_any", values: ["2", "bad"] },
                { output: "flags", op: "contains_any", values: ["true", "bad"] },
              ],
              to: "end",
            },
          ],
        },
      },
    });
    const signals = signalEntries(draft.steps[0]);
    expect(signals[0].itemKind).toBe("number");
    expect(signals[1].itemKind).toBe("boolean");
    draft.steps[0] = patchStepDraft(draft.steps[0], { routing: draft.steps[0].routing });
    const body = serializeTemplateDraft(draft);
    const step = (body.steps as Record<string, { routing: Array<{ when: Array<Record<string, unknown>> }> }>).a;
    expect(step.routing[0].when[0].values).toEqual([2, "bad"]);
    expect(step.routing[0].when[1].values).toEqual([true, "bad"]);
  });
});

describe("内置条目（step_response）", () => {
  const draft = parseDevPipeline();

  it("键生成与选项池：每步骤一个内置条目，detector 的 loop 不进池", () => {
    expect(builtinResponseKey("archer")).toBe("archer.step_response");
    const options = builtinArtifactOptions(draft.steps);
    expect(options).toHaveLength(draft.steps.length);
    expect(options[0]).toEqual({ key: "archer.step_response", label: "archer · StepResponse" });
  });

  it("内置条目显示名统一 StepResponse（human / agent 同名，#154）", () => {
    const humanDraft = parseTemplateBody({
      name: "free-judge",
      entry: "note",
      steps: {
        note: { type: "human", config: "请写明诉求" },
        judge: { provider: "opencode", config: "判断" },
      },
    });
    expect(builtinArtifactOptions(humanDraft.steps)).toEqual([
      { key: "note.step_response", label: "note · StepResponse" },
      { key: "judge.step_response", label: "judge · StepResponse" },
    ]);
    expect(builtinLabelOf("note.step_response", humanDraft.steps)).toBe("note · StepResponse");
    expect(builtinLabelOf("plan", humanDraft.steps)).toBeNull();
  });
});

describe("human 默认值", () => {
  it("preserves enum defaults and old human timeout fields until edited", () => {
    const draft = parseTemplateBody({
      name: "approval",
      entry: "gate",
      steps: {
        gate: {
          type: "human",
          config: "请确认",
          timeout_seconds: 30,
          default_value: "通过",
          outputs: [{ name: "decision", format: { type: "enum", values: ["通过", "驳回"] } }],
        },
      },
    });
    expect(draft.steps[0].defaultValue).toBe("通过");
    const body = serializeTemplateDraft(draft);
    const step = (body.steps as Record<string, Record<string, unknown>>).gate;
    expect(step.default_value).toBe("通过");
    expect(step.timeout_seconds).toBe(30);
  });
});

describe("human per-option follow-up prompts", () => {
  const twoPhaseBody = {
    name: "two-phase",
    entry: "confirm",
    steps: {
      confirm: {
        type: "human",
        config: "请确认",
        input_prompts: { "驳回": "请补充驳回意见" },
        outputs: [{ name: "decision", format: { type: "enum", values: ["通过", "驳回"] } }],
      },
    },
  };

  function editChoices(values: string[], overrides: Record<string, unknown> = {}) {
    const draft = parseTemplateBody({
      ...twoPhaseBody,
      steps: { confirm: { ...twoPhaseBody.steps.confirm, ...overrides } },
    });
    const step = draft.steps[0];
    draft.steps[0] = patchStepDraft(step, {
      outputs: [{ ...step.outputs[0], format: { type: "enum", values } }],
    });
    return (serializeTemplateDraft(draft).steps as Record<string, Record<string, unknown>>).confirm;
  }

  it("migrates a renamed follow-up choice and removes legacy fields on edit", () => {
    const step = editChoices(["通过", "Revise"], {
      input_prompts: undefined, input_values: ["驳回"], input_config: "Explain",
    });
    expect(step.input_prompts).toEqual({ Revise: "Explain" });
    expect(step).not.toHaveProperty("input_values");
    expect(step).not.toHaveProperty("input_config");
  });

  it("removes a deleted choice without transferring its prompt to the next row", () => {
    expect(editChoices(["驳回"], { input_prompts: { "通过": "Explain" } })).not.toHaveProperty("input_prompts");
    expect(editChoices([])).not.toHaveProperty("input_prompts");
  });

  it("keeps prompts attached to their values when reordered or inserted", () => {
    expect(editChoices(["驳回", "通过"]).input_prompts).toEqual({ "驳回": "请补充驳回意见" });
    expect(editChoices(["New", "通过", "驳回"]).input_prompts).toEqual({ "驳回": "请补充驳回意见" });
  });

  it("drops stale prompt keys when the enum is explicitly edited", () => {
    expect(editChoices(["通过", "Revise"], { input_prompts: { Missing: "Old", Revise: "Explain" } }).input_prompts)
      .toEqual({ Revise: "Explain" });
  });

  it("renames or clears a referenced default with the enum edit", () => {
    expect(editChoices(["Approve", "驳回"], { default_value: "通过" }).default_value).toBe("Approve");
    expect(editChoices(["驳回"], { default_value: "通过" })).not.toHaveProperty("default_value");
  });

  it("clears hidden old selections when a visible follow-up prompt is edited", () => {
    const draft = parseTemplateBody({
      ...twoPhaseBody,
      steps: { confirm: { ...twoPhaseBody.steps.confirm, input_values: ["Missing"], input_config: "Explain", input_prompts: undefined } },
    });
    draft.steps[0] = patchStepDraft(draft.steps[0], {
      inputPrompts: { ...draft.steps[0].inputPrompts, "驳回": "New prompt" },
    });
    const step = (serializeTemplateDraft(draft).steps as Record<string, Record<string, unknown>>).confirm;
    expect(step.input_prompts).toEqual({ "驳回": "New prompt" });
    expect(step).not.toHaveProperty("input_values");
    expect(step).not.toHaveProperty("input_config");
  });

  it("uses only the first enum when another output is edited", () => {
    const draft = parseTemplateBody(twoPhaseBody);
    const step = draft.steps[0];
    draft.steps[0] = patchStepDraft(step, {
      outputs: [...step.outputs, { name: "extra", format: { type: "enum", values: ["Other"] }, updateMode: "overwrite" }],
    });
    expect(draft.steps[0].inputPrompts).toEqual({ "驳回": "请补充驳回意见" });
  });

  it("reads and saves input_prompts", () => {
    const draft = parseTemplateBody(twoPhaseBody);
    expect(draft.steps[0].inputPrompts).toEqual({ "驳回": "请补充驳回意见" });
    const body = serializeTemplateDraft(draft);
    const step = (body.steps as Record<string, Record<string, unknown>>).confirm;
    expect(step.input_prompts).toEqual({ "驳回": "请补充驳回意见" });
  });

  it("omits an empty prompt map", () => {
    const draft = parseTemplateBody(twoPhaseBody);
    draft.steps[0].inputPrompts = {};
    const body = serializeTemplateDraft(draft);
    const step = (body.steps as Record<string, Record<string, unknown>>).confirm;
    expect(step).not.toHaveProperty("input_prompts");
  });

  it("非 human 步骤即使草稿残留也不写这两个键（服务端拒收其他类型声明）", () => {
    const draft = parseTemplateBody({
      name: "agent-only",
      entry: "a",
      steps: { a: { provider: "p", config: "x" } },
    });
    draft.steps[0].inputPrompts = { "通过": "残留" };
    const body = serializeTemplateDraft(draft);
    const step = (body.steps as Record<string, Record<string, unknown>>).a;
    expect(step).not.toHaveProperty("input_prompts");
  });
});

describe("firstIssue（服务端校验结果的展示取值）", () => {
  it("error 优先于 warning；空结果返回 null", () => {
    expect(firstIssue({ errors: ["步骤 a: config 必填"], warnings: ["步骤 a 的条目 v 分支未覆盖取值"] })).toBe("步骤 a: config 必填");
    expect(firstIssue({ errors: [], warnings: ["步骤 a 的条目 v 分支未覆盖取值"] })).toBe("步骤 a 的条目 v 分支未覆盖取值");
    expect(firstIssue({ errors: [], warnings: [] })).toBe(null);
    expect(firstIssue(null)).toBe(null);
  });
});

describe("stepTargets / branchEdgeLabel", () => {
  it("步骤级单表的目标汇总", () => {
    const draft = parseDevPipeline();
    const clara = draft.steps.find((step) => step.id === "clara_review")!;
    expect(stepTargets(clara)).toEqual(["archer", "cody", "manual_review"]);
    const archer = draft.steps.find((step) => step.id === "archer")!;
    expect(stepTargets(archer)).toEqual(["clara_review"]);
  });

  it("边标签：原子自带条目名，合取用 ∧ 连接，true 显示 always，otherwise 原样", () => {
    const branch = (when: BranchDraft["when"]): BranchDraft => ({ id: "b", when, to: { kind: "end" } });
    expect(branchEdgeLabel(branch({ kind: "conditions", atoms: [{ output: "verdict", op: "match", value: "通过", values: [] }] }))).toBe("verdict=通过");
    expect(branchEdgeLabel(branch({ kind: "conditions", atoms: [{ output: "verdict", op: "in", value: "", values: ["通过", "需修改"] }] }))).toBe("verdict in 通过/需修改");
    expect(branchEdgeLabel(branch({ kind: "conditions", atoms: [{ output: "tags", op: "contains", value: "风险", values: [] }] }))).toBe("tags ∋ 风险");
    expect(branchEdgeLabel(branch({ kind: "true" }))).toBe("always");
    expect(branchEdgeLabel(branch({ kind: "otherwise" }))).toBe("otherwise");
    expect(
      branchEdgeLabel(
        branch({
          kind: "conditions",
          atoms: [
            { output: "tags", op: "contains", value: "风险", values: [] },
            { output: "verdict", op: "match", value: "通过", values: [] },
          ],
        }),
      ),
    ).toBe("tags ∋ 风险 ∧ verdict=通过");
    expect(branchEdgeLabel({ ...branch({ kind: "true" }), continue: true })).toBe("always ·→");
  });

  it("detector 连线标签：loop=true / loop=false", () => {
    expect(
      branchEdgeLabel({ id: "b", when: { kind: "conditions", atoms: [{ output: "loop", op: "match", value: "true", values: [] }] }, to: { kind: "end" } }),
    ).toBe("loop=true");
    expect(
      branchEdgeLabel({ id: "b", when: { kind: "conditions", atoms: [{ output: "loop", op: "match", value: "false", values: [] }] }, to: { kind: "steps", ids: ["x"] } }),
    ).toBe("loop=false");
  });
});

describe("autoLayout", () => {
  it("确定性：同一草稿两次布局结果一致；END 排在最后一列", () => {
    const draft = parseDevPipeline();
    const first = autoLayout(draft);
    const second = autoLayout(parseDevPipeline());
    expect(first).toEqual(second);
    // archer 是 entry，位于第一列最左
    expect(first.archer.x).toBe(56);
    // END 伪节点排在最后一列
    expect(first[END_NODE_ID].x).toBeGreaterThan(first.verify.x);
    // 链式深度：cody 在 clara_review 右侧一列
    expect(first.cody.x).toBe(first.clara_review.x + 248);
  });
});

describe("nextStepName", () => {
  it("取第一个未被占用的 step_N / human_N / loop_N", () => {
    const draft = newTemplateDraft();
    draft.steps.push({ id: "step_1", type: "agent", provider: "p", config: "x", extraInputs: [], extraInputTitles: {}, routing: [], outputs: [], extra: {} });
    expect(nextStepName(draft, "agent")).toBe("step_2");
    expect(nextStepName(draft, "human")).toBe("human_1");
    expect(nextStepName(draft, "loop_count_detector")).toBe("loop_1");
  });
});

describe("newStepDraft（detector 预置扁平声明骨架）", () => {
  it("detector 步骤带 watch/limit 骨架、无 outputs 预置；agent 步骤为空骨架", () => {
    const detector = newStepDraft("loop_check", "loop_count_detector", undefined);
    expect(detector.detector).toEqual({ watch: "", limit: 3 });
    expect(detector.outputs).toEqual([]);
    const agent = newStepDraft("a", "agent", "p");
    expect(agent.outputs).toEqual([]);
    expect(agent.routing).toEqual([]);
  });
});

describe("outputs consume 往返", () => {
  it("consume=once 解析并在序列化时保留；缺省不输出该字段", () => {
    const body = {
      name: "consume-t",
      entry: "a",
      steps: {
        a: {
          provider: "fake",
          config: "c",
          outputs: [
            { name: "opinion", format: { type: "string" }, consume: "once" },
            { name: "note", format: { type: "string" } },
          ],
        },
      },
    };
    const draft = parseTemplateBody(body);
    const entryA = draft.steps.find((step) => step.id === "a")!.outputs;
    expect(entryA[0].consume).toBe("once");
    expect(entryA[1].consume).toBeUndefined();
    const serialized = serializeTemplateDraft(draft);
    const steps = serialized.steps as Record<string, { outputs: unknown[] }>;
    const outputs = steps.a.outputs as Record<string, unknown>[];
    expect(outputs[0].consume).toBe("once");
    expect("consume" in outputs[1]).toBe(false);
  });
});

describe("on_human_request 往返（Issue #91 默认值翻转为 pause）", () => {
  it("解析：声明的值进草稿，非法值与缺省一律 undefined", () => {
    const declared = parseTemplateBody({
      name: "hr",
      entry: "a",
      steps: { a: { provider: "p", config: "c", on_human_request: "terminate" } },
    });
    expect(declared.steps.find((step) => step.id === "a")!.onHumanRequest).toBe("terminate");

    const invalid = parseTemplateBody({
      name: "hr2",
      entry: "a",
      steps: { a: { provider: "p", config: "c", on_human_request: "wait" } },
    });
    expect(invalid.steps.find((step) => step.id === "a")!.onHumanRequest).toBeUndefined();
  });

  it("序列化：声明时落盘，undefined 不落盘（保持缺省不占字段）", () => {
    const terminate = newTemplateDraft();
    terminate.name = "t1";
    terminate.entry = "a";
    terminate.steps.push({
      id: "a",
      type: "agent",
      provider: "p",
      config: "c",
      extraInputs: [],
      extraInputTitles: {},
      routing: [],
      outputs: [],
      extra: {},
      onHumanRequest: "terminate",
    });
    const terminateBody = serializeTemplateDraft(terminate);
    const terminateSteps = terminateBody.steps as Record<string, Record<string, unknown>>;
    expect(terminateSteps.a.on_human_request).toBe("terminate");

    const unset = newTemplateDraft();
    unset.name = "t2";
    unset.entry = "a";
    unset.steps.push({
      id: "a",
      type: "agent",
      provider: "p",
      config: "c",
      extraInputs: [],
      extraInputTitles: {},
      routing: [],
      outputs: [],
      extra: {},
    });
    const unsetBody = serializeTemplateDraft(unset);
    const unsetSteps = unsetBody.steps as Record<string, Record<string, unknown>>;
    expect("on_human_request" in unsetSteps.a).toBe(false);
  });

  it("human 步骤声明 on_human_request 的拦截由服务端负责（模板校验单点化）", () => {
    const draft = newTemplateDraft();
    draft.name = "human-hr";
    draft.entry = "h";
    draft.steps.push({
      id: "h",
      type: "human",
      config: "x",
      extraInputs: [],
      extraInputTitles: {},
      routing: [],
      outputs: [],
      extra: {},
      onHumanRequest: "pause",
    });
    const body = serializeTemplateDraft(draft);
    const steps = body.steps as Record<string, Record<string, unknown>>;
    expect(steps.h.on_human_request).toBe("pause");
  });
});


describe("StepResponse consume", () => {
  it.each(["agent", "human", "loop_count_detector"])("%s preserves once and can return to always", (type) => {
    const draft = parseTemplateBody({ name: "consume", entry: "a", steps: { a: { type, config: "x", step_response: { consume: "once" } } } });
    expect(draft.steps[0].stepResponseConsume).toBe("once");
    expect(draft.steps[0].extra).not.toHaveProperty("step_response");
    const body = serializeTemplateDraft(draft);
    expect((body.steps as Record<string, Record<string, unknown>>).a.step_response).toEqual({ consume: "once" });
    expect(parseTemplateBody(body).steps[0].stepResponseConsume).toBe("once");
    draft.steps[0].stepResponseConsume = "always";
    expect((serializeTemplateDraft(draft).steps as Record<string, Record<string, unknown>>).a).not.toHaveProperty("step_response");
  });

  it.each([{}, { consume: "always" }])("preserves an explicit default response setting %j", (step_response) => {
    const draft = parseTemplateBody({ name: "x", entry: "a", steps: { a: { config: "x", step_response } } });
    expect(draft.steps[0].stepResponseConsume).toBe("always");
    expect((serializeTemplateDraft(draft).steps as Record<string, Record<string, unknown>>).a.step_response).toEqual(step_response);
  });

  it.each([null, "once", { consume: "invalid" }, { consume: null }, { update_mode: "append" }])("preserves invalid configuration for server validation: %j", (step_response) => {
    const draft = parseTemplateBody({ name: "x", entry: "a", steps: { a: { config: "x", step_response } } });
    expect((serializeTemplateDraft(draft).steps as Record<string, Record<string, unknown>>).a.step_response).toEqual(step_response);
  });
});

// ---------- 多 provider 候选（providers 列表写法与旧单候选互斥） ----------

describe("providers 候选列表（解析与序列化）", () => {
  it("列表写法解析为 providers 草稿；序列化只写 providers 不写四个单字段", () => {
    const draft = parseTemplateBody({
      name: "multi",
      entry: "a",
      steps: {
        a: {
          config: "x",
          providers: [
            { provider: "kimi", agent: "plan" },
            { provider: "codex", model: "m1", thought_level: "high" },
          ],
        },
      },
    });
    const step = draft.steps[0];
    expect(step.providers).toMatchObject([
      { provider: "kimi", agent: "plan" },
      { provider: "codex", model: "m1", thoughtLevel: "high" },
    ]);
    const body = serializeTemplateDraft(draft);
    const record = (body.steps as Record<string, Record<string, unknown>>).a;
    expect(record.providers).toEqual([
      { provider: "kimi", agent: "plan" },
      { provider: "codex", model: "m1", thought_level: "high" },
    ]);
    expect(record).not.toHaveProperty("provider");
    expect(record).not.toHaveProperty("agent");
    expect(record).not.toHaveProperty("thought_level");
    expect(record).not.toHaveProperty("model");
  });

  it("列表写法的读取-保存往返保持一致（每项只保留有值的键）", () => {
    const body = {
      name: "multi",
      entry: "a",
      steps: {
        a: {
          config: "x",
          providers: [{ provider: "kimi" }, { provider: "codex", agent: "build" }],
        },
      },
    };
    const roundtrip = serializeTemplateDraft(parseTemplateBody(body));
    expect((roundtrip.steps as Record<string, Record<string, unknown>>).a.providers).toEqual(
      (body.steps.a as Record<string, unknown>).providers,
    );
  });

  it("keeps malformed rows and empty provider lists for server validation", () => {
    const draft = parseTemplateBody({
      name: "mixed",
      entry: "a",
      steps: {
        a: {
          config: "x",
          provider: "kimi",
          providers: [{ agent: "no-provider" }, { provider: "codex" }],
        },
      },
    });
    expect(draft.steps[0].providers).toMatchObject([{ provider: "", agent: "no-provider" }, { provider: "codex" }]);
    expect((serializeTemplateDraft(draft).steps as Record<string, Record<string, unknown>>).a.providers).toEqual([{ agent: "no-provider" }, { provider: "codex" }]);
    const draftEmpty = parseTemplateBody({
      name: "empty",
      entry: "a",
      steps: { a: { config: "x", provider: "kimi", providers: [] } },
    });
    expect(draftEmpty.steps[0].providers).toBeUndefined();
  });

  it("旧单候选格式不带 providers 键；草稿未声明列表时序列化维持单字段", () => {
    const draft = parseTemplateBody({
      name: "single",
      entry: "a",
      steps: { a: { config: "x", provider: "kimi", agent: "plan", model: "m1", thought_level: "high" } },
    });
    expect(draft.steps[0].providers).toBeUndefined();
    const body = serializeTemplateDraft(draft);
    const record = (body.steps as Record<string, Record<string, unknown>>).a;
    expect(record).not.toHaveProperty("providers");
    expect(record.provider).toBe("kimi");
    expect(record.agent).toBe("plan");
  });
});

describe("stepTargetLine（画布节点执行者行）", () => {
  const base = { id: "a", type: "agent" as const, config: "x", extraInputs: [], extraInputTitles: {}, routing: [], outputs: [], extra: {} };

  it("providers 列表显示第一家与候选总数 ×N", () => {
    expect(
      stepTargetLine({
        ...base,
        providers: [
          { provider: "kimi", agent: "plan" },
          { provider: "codex" },
          { provider: "zcode" },
        ],
      }),
    ).toBe("Agent · kimi · plan ×3");
  });

  it("单候选列表不加总数标记，旧单字段格式维持原样", () => {
    expect(stepTargetLine({ ...base, providers: [{ provider: "kimi" }] })).toBe("Agent · kimi");
    expect(stepTargetLine({ ...base, provider: "kimi", agent: "plan" })).toBe("Agent · kimi · plan");
    expect(stepTargetLine({ ...base, provider: undefined })).toBe("Agent · —");
  });

  it("human 步骤显示 type: human", () => {
    expect(stepTargetLine({ ...base, type: "human" as const, provider: undefined })).toBe("type: human");
  });

  it("marks a human step that has follow-up prompts", () => {
    expect(
      stepTargetLine({ ...base, type: "human" as const, provider: undefined, inputPrompts: { "驳回": "请补充" } }),
    ).toBe("type: human · choice+input");
    // 勾选清空后回到单段标记
    expect(
      stepTargetLine({ ...base, type: "human" as const, provider: undefined, inputPrompts: {} }),
    ).toBe("type: human");
  });
});


describe("original template data", () => {
  function readStep(draft: ReturnType<typeof parseTemplateBody>) {
    return (serializeTemplateDraft(draft).steps as Record<string, Record<string, unknown>>).a;
  }

  it.each([null, [], "invalid", [null, 7, { agent: 9 }, { provider: "codex", model: false, extension: 1 }]])(
    "preserves malformed candidates and mixed syntax: %j", (providers) => {
      const original = { config: "x", provider: 3, agent: false, model: null,
        thought_level: [], providers, extension: { enabled: true } };
      const draft = parseTemplateBody({ name: "raw", entry: "a", steps: { a: original } });
      expect(readStep(draft)).toEqual(original);
      draft.steps[0] = patchStepDraft(draft.steps[0], { config: "edited" });
      expect(readStep(draft)).toEqual({ ...original, config: "edited" });
    },
  );

  it("edits one candidate field without correcting other errors or unknown fields", () => {
    const original = { provider: "kimi", providers: [null,
      { provider: "codex", agent: 5, model: false, thought_level: null, extension: 1 }], config: "x" };
    const draft = parseTemplateBody({ name: "raw", entry: "a", steps: { a: original } });
    const rows = draft.steps[0].providers!;
    draft.steps[0] = patchStepDraft(draft.steps[0], { providers: [rows[0], patchProviderCandidate(rows[1], { model: "new" })] });
    expect(readStep(draft)).toEqual({ ...original, providers: [null,
      { ...original.providers[1], model: "new" }] });
  });

  it("replaces an explicitly cleared invalid override even when display values match", () => {
    const draft = parseTemplateBody({ name: "raw", entry: "a", steps: {
      a: { provider: "codex", agent: 5, model: false, config: "x" },
    } });
    draft.steps[0] = patchStepDraft(draft.steps[0], { agent: null });
    expect(readStep(draft)).toEqual({ provider: "codex", model: false, config: "x" });
  });

  it("keeps candidate extensions attached to their rows when reordered or removed", () => {
    const providers = [{ provider: "kimi", extension: 1 }, { provider: "codex", extension: 2 }, null];
    const draft = parseTemplateBody({ name: "raw", entry: "a", steps: { a: { providers, config: "x" } } });
    const rows = draft.steps[0].providers!;
    draft.steps[0] = patchStepDraft(draft.steps[0], { providers: [rows[1], rows[0]] });
    expect(readStep(draft).providers).toEqual([providers[1], providers[0]]);
  });

  it("switches provider syntax only after a deliberate form action", () => {
    const draft = parseTemplateBody({ name: "raw", entry: "a", steps: {
      a: { provider: "kimi", agent: "plan", config: "x" },
    } });
    draft.steps[0] = patchStepDraft(draft.steps[0], { providers: [{ provider: "codex" }] });
    expect(readStep(draft)).toEqual({ config: "x", providers: [{ provider: "codex" }] });
    draft.steps[0] = patchStepDraft(draft.steps[0], { providers: [] });
    expect(readStep(draft)).toEqual({ config: "x", provider: "kimi", agent: "plan" });
    draft.steps[0] = patchStepDraft(draft.steps[0], { type: "human", provider: undefined, agent: null });
    expect(readStep(draft)).toEqual({ config: "x", type: "human" });
  });
});

describe("human follow-up field edits", () => {
  it("clears malformed original fields when empty display values are explicitly submitted", () => {
    const draft = parseTemplateBody({ name: "raw-human", entry: "a", steps: {
      a: { type: "human", config: "Confirm", input_values: null, input_config: 42, extension: "keep" },
    } });
    draft.steps[0] = patchStepDraft(draft.steps[0], { inputPrompts: {} });
    const step = (serializeTemplateDraft(draft).steps as Record<string, Record<string, unknown>>).a;
    expect(step).toEqual({ type: "human", config: "Confirm", extension: "keep" });
  });

  it("removes original follow-up fields when the type control explicitly clears them", () => {
    const draft = parseTemplateBody({ name: "raw-human", entry: "a", steps: {
      a: { type: "human", config: "Confirm", input_values: null, input_config: 42 },
    } });
    draft.steps[0] = patchStepDraft(draft.steps[0], {
      type: "agent", provider: "codex", inputPrompts: undefined,
    });
    const step = (serializeTemplateDraft(draft).steps as Record<string, Record<string, unknown>>).a;
    expect(step).toEqual({ provider: "codex", config: "Confirm" });
  });
});


describe("additional input type changes", () => {
  function titledStep() {
    return parseTemplateBody({ name: "types", entry: "a", steps: {
      a: {
        provider: "p",
        config: "Read",
        extra_inputs: ["source.step_response"],
        extra_input_titles: { "source.step_response": "Source result" },
      },
      source: { provider: "p", config: "Write" },
    } }).steps[0];
  }

  it("preserves inputs between prompt step types", () => {
    const human = patchStepDraft(titledStep(), { type: "human" });
    expect(human.extraInputs).toEqual(["source.step_response"]);
    expect(human.extraInputTitles).toEqual({ "source.step_response": "Source result" });
  });

  it.each(["loop_count_detector", "for_each"] as const)(
    "clears inputs when switching to and back from %s",
    (type) => {
      const restricted = patchStepDraft(titledStep(), { type });
      expect(restricted.extraInputs).toEqual([]);
      expect(restricted.extraInputTitles).toEqual({});

      const agent = patchStepDraft(restricted, { type: "agent" });
      expect(agent.extraInputs).toEqual([]);
      expect(agent.extraInputTitles).toEqual({});
    },
  );
});

describe("additional input serialization", () => {
  it("preserves prompt order and titles across parse, save, and reload", () => {
    const body = {
      name: "ordered-inputs",
      entry: "reader",
      steps: {
        reader: {
          provider: "p",
          config: "Read",
          extra_inputs: ["each.item", "design.step_response"],
          extra_input_titles: {
            "each.item": "Current task",
            "design.step_response": "Approved plan",
          },
        },
        design: { provider: "p", config: "Design" },
        each: { type: "for_each", items: "tasks" },
      },
    };

    const saved = serializeTemplateDraft(parseTemplateBody(body));
    const reloaded = parseTemplateBody(saved).steps[0];
    expect(reloaded.extraInputs).toEqual(["each.item", "design.step_response"]);
    expect(reloaded.extraInputTitles).toEqual({
      "each.item": "Current task",
      "design.step_response": "Approved plan",
    });
  });
});


describe("step rename references", () => {
  it("preserves references after serialization and reload without editing user text", () => {
    const body = {
      name: "rename", entry: "old", final_response: { artifact: "old.step_response" },
      steps: {
        old: { type: "human", config: "Keep old.step_response in this instruction", routing: [{ when: true, to: "reader" }] },
        old_copy: { provider: "fake", config: "Other" },
        reader: { provider: "fake", config: "Read", extra_inputs: ["old.step_response", "old_copy.step_response", "old.custom"], extra_input_titles: { "old.step_response": "Original result", "old.custom": "Custom result" }, routing: [{ when: true, to: "old" }], outputs: [{ name: "old.custom", format: { type: "string" } }] },
        detector: { type: "loop_count_detector", watch: "old", limit: 3 },
      },
    };
    const renamed = serializeTemplateDraft(renameTemplateStep(parseTemplateBody(body), "old", "new"));
    const steps = renamed.steps as Record<string, Record<string, unknown>>;
    expect(renamed.entry).toBe("new");
    expect(renamed.final_response).toEqual({ artifact: "new.step_response" });
    expect(steps.old).toBeUndefined();
    expect(steps.reader.extra_inputs).toEqual(["new.step_response", "old_copy.step_response", "old.custom"]);
    expect(steps.reader.extra_input_titles).toEqual({ "new.step_response": "Original result", "old.custom": "Custom result" });
    expect(steps.reader.routing).toEqual([{ when: true, to: "new" }]);
    expect(steps.detector.watch).toBe("new");
    expect(steps.new.config).toBe(body.steps.old.config);
    expect(serializeTemplateDraft(parseTemplateBody(renamed))).toEqual(renamed);
  });
  it("renames loop and iterator built-ins but leaves independent output names alone", () => {
    const draft = parseTemplateBody({ name: "iterator", entry: "each", final_response: { artifact: "each.item" }, steps: {
      each: { type: "for_each", items: "tasks" },
      reader: { provider: "fake", config: "Read", extra_inputs: ["each.item", "each.index", "each.total", "each.has_item", "each.custom"] },
    } });
    const next = renameTemplateStep(draft, "each", "items");
    expect(next.steps[1].extraInputs).toEqual(["items.item", "items.index", "items.total", "items.has_item", "each.custom"]);
    expect(next.finalResponse).toEqual({ kind: "artifact", key: "items.item" });
    expect(renameTemplateStep(draft, "each", "reader")).toBe(draft);
  });
});

// auto_reply（Issue #276，templates.md §4.4.4）：步骤只接受 type /
// max_reply_count / auto_reply_content / step_response / routing 五个字段；
// 路由固定引用内置布尔条目 auto_reply（裸名）。
describe("auto_reply 步骤（Issue #276）", () => {
  const REPLY_BODY = {
    name: "auto-reply",
    entry: "review",
    steps: {
      review: { provider: "fake", config: "Review the question", routing: [{ when: true, to: "gate" }] },
      gate: {
        type: "auto_reply",
        max_reply_count: 2,
        auto_reply_content: "Please review your question again.",
        step_response: { consume: "once" },
        routing: [
          { when: [{ output: "auto_reply", op: "match", value: true }], to: "review" },
          { when: [{ output: "auto_reply", op: "match", value: false }], to: "human_gate" },
        ],
      },
      human_gate: { type: "human", config: "人工确认" },
    },
  };

  it("解析：type / 两个参数 / consume / 两条路由进草稿", () => {
    const draft = parseTemplateBody(REPLY_BODY);
    const gate = draft.steps.find((step) => step.id === "gate")!;
    expect(gate.type).toBe("auto_reply");
    expect(gate.autoReply).toEqual({ maxReplyCount: 2, content: "Please review your question again." });
    expect(gate.stepResponseConsume).toBe("once");
    expect(gate.routing).toHaveLength(2);
  });

  it("序列化：只写允许的五个字段，路由值保持 JSON 布尔", () => {
    const draft = parseTemplateBody(REPLY_BODY);
    const steps = serializeTemplateDraft(draft).steps as Record<string, Record<string, unknown>>;
    expect(steps.gate).toEqual({
      type: "auto_reply",
      max_reply_count: 2,
      auto_reply_content: "Please review your question again.",
      step_response: { consume: "once" },
      routing: [
        { when: [{ output: "auto_reply", op: "match", value: true }], to: "review" },
        { when: [{ output: "auto_reply", op: "match", value: false }], to: "human_gate" },
      ],
    });
  });

  it("新建骨架：max 缺省 1、内容空串；0 计数合法并写入", () => {
    const step = newStepDraft("reply_1", "auto_reply", undefined);
    expect(step.autoReply).toEqual({ maxReplyCount: 1, content: "" });
    const draft = newTemplateDraft();
    draft.name = "t";
    draft.entry = "reply_1";
    draft.steps.push({ ...step, autoReply: { maxReplyCount: 0, content: "x" } });
    const steps = serializeTemplateDraft(draft).steps as Record<string, Record<string, unknown>>;
    expect(steps.reply_1).toEqual({ type: "auto_reply", max_reply_count: 0, auto_reply_content: "x" });
  });

  it("类型切换：agent 步骤切成 auto_reply 后序列化不带 provider / config / outputs", () => {
    const draft = parseTemplateBody({
      name: "sw",
      entry: "a",
      steps: { a: { provider: "fake", agent: "archer", config: "Do", outputs: [{ name: "plan", format: { type: "string" } }] } },
    });
    const switched = patchStepDraft(draft.steps[0], {
      type: "auto_reply",
      provider: undefined,
      agent: null,
      autoReply: { maxReplyCount: 2, content: "Again" },
    });
    const steps = serializeTemplateDraft({ ...draft, steps: [switched] }).steps as Record<string, Record<string, unknown>>;
    expect(steps.a).toEqual({ type: "auto_reply", max_reply_count: 2, auto_reply_content: "Again" });
  });

  it("条件词汇表：只有内置布尔条目 auto_reply", () => {
    const draft = parseTemplateBody(REPLY_BODY);
    const gate = draft.steps.find((step) => step.id === "gate")!;
    expect(signalEntries(gate)).toEqual([{ name: "auto_reply", kind: "boolean", enumValues: null }]);
  });

  it("产物池与显示名：含 <id>.auto_reply 与 <id>.step_response", () => {
    const draft = parseTemplateBody(REPLY_BODY);
    const options = builtinArtifactOptions(draft.steps);
    expect(options).toContainEqual({ key: "gate.step_response", label: "gate · StepResponse" });
    expect(options).toContainEqual({ key: "gate.auto_reply", label: "gate · auto_reply" });
    expect(builtinLabelOf("gate.auto_reply", draft.steps)).toBe("gate · auto_reply");
    expect(builtinLabelOf("gate.loop", draft.steps)).toBeNull();
  });

  it("画布目标行显示最大次数，命名前缀 reply_", () => {
    const draft = parseTemplateBody(REPLY_BODY);
    const gate = draft.steps.find((step) => step.id === "gate")!;
    expect(stepTargetLine(gate)).toBe("Auto reply · max 2");
    expect(nextStepName(draft, "auto_reply")).toBe("reply_1");
  });

  it("重命名步骤同步 auto_reply 内置产物键", () => {
    const draft = parseTemplateBody({
      name: "rn",
      entry: "gate",
      final_response: { artifact: "gate.auto_reply" },
      steps: {
        gate: { type: "auto_reply", max_reply_count: 1, auto_reply_content: "Again" },
        reader: { provider: "fake", config: "Read", extra_inputs: ["gate.auto_reply", "gate.step_response"] },
      },
    });
    const next = renameTemplateStep(draft, "gate", "auto_gate");
    expect(next.finalResponse).toEqual({ kind: "artifact", key: "auto_gate.auto_reply" });
    expect(next.steps[1].extraInputs).toEqual(["auto_gate.auto_reply", "auto_gate.step_response"]);
  });

  it("画布拖线入口在两条规则后拒绝第三条规则", () => {
    const draft = parseTemplateBody(REPLY_BODY);
    const gate = draft.steps.find((step) => step.id === "gate")!;
    // gate already holds the required true/false pair — a third drag-out is dropped
    expect(acceptsOutgoingRule(gate)).toBe(false);
    expect(acceptsOutgoingRule({ ...gate, routing: gate.routing.slice(0, 1) })).toBe(true);
    expect(acceptsOutgoingRule({ ...gate, routing: [] })).toBe(true);
    // Other step types keep the existing drag-out behavior.
    const review = draft.steps.find((step) => step.id === "review")!;
    expect(acceptsOutgoingRule(review)).toBe(true);
  });

  it("非法计数值按原文保留，交给服务端写入校验报错", () => {
    const draft = parseTemplateBody({
      name: "bad",
      entry: "gate",
      steps: { gate: { type: "auto_reply", max_reply_count: true, auto_reply_content: "x" } },
    });
    expect(draft.steps[0].autoReply?.maxReplyCount).toBe("true");
  });
});

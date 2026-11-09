import { describe, expect, it } from "vitest";

import {
  autoLayout,
  END_NODE_ID,
  FAILED_NODE_ID,
  firstIssue,
  nextStepName,
  newTemplateDraft,
  parseTemplateBody,
  serializeTemplateDraft,
  transitionEdgeLabel,
  transitionRowSummary,
  validateTemplate,
  type TemplateDraft,
} from "./model";

// templates.md §10 的 dev-pipeline 示例：字段最全的真实模板，解析 / 序列化 /
// 校验 / 布局的共用素材。
const DEV_PIPELINE_BODY = {
  name: "dev-pipeline",
  entry: "archer",
  deliverables: ["plan", "delivery_report"],
  final_response: { artifact: "delivery_report" },
  formatter: { provider: "opencode" },
  steps: {
    archer: {
      provider: "opencode",
      agent: "archer",
      config: "请完成方案设计",
      outputs: [{ name: "plan", format: "origin", update_mode: "overwrite" }],
    },
    clara_review: {
      provider: "opencode",
      agent: "clara",
      extra_inputs: ["plan"],
      config: "请审阅该方案",
      outputs: [
        { name: "verdict", format: { type: "enum", values: ["通过", "需修改", "需人工确认"] } },
        { name: "review_verdict", format: { type: "enum", values: ["通过", "需修改", "需人工确认"] } },
      ],
    },
    cody: { provider: "opencode", agent: "cody", extra_inputs: ["plan"], config: "按方案实施开发" },
    clara_code_review: {
      provider: "opencode",
      agent: "clara",
      config: "review 当前分支",
      outputs: [{ name: "code_verdict", format: { type: "enum", values: ["通过", "需修改", "需人工确认"] } }],
    },
    saber: {
      provider: "opencode",
      agent: "saber",
      config: "完成分支提交与 MR 流程",
      outputs: [{ name: "delivery_report", format: "origin" }],
    },
    verify: {
      provider: "opencode",
      agent: "saber",
      config: "执行最终验证",
      outputs: [{ name: "final_verdict", format: { type: "enum", values: ["通过", "不通过"] } }],
    },
    manual_review: { provider: "opencode", agent: "saber", extra_inputs: ["plan"], config: "汇总进展" },
  },
  transitions: [
    { from: "archer", when: { status: "completed" }, to: "clara_review" },
    { from: "clara_review", when: { "output.verdict": "需修改" }, to: "archer", max_loops: 2 },
    { from: "clara_review", when: { "output.verdict": "通过" }, to: "cody" },
    { from: "clara_review", when: { "output.verdict": "需人工确认" }, to: "manual_review" },
    { from: "clara_review", when: "otherwise", to: "manual_review" },
    { from: "cody", when: { status: "completed" }, to: "clara_code_review" },
    { from: "clara_code_review", when: { "output.code_verdict": "需修改" }, to: "cody", max_loops: 2 },
    { from: "clara_code_review", when: { "output.code_verdict": "通过" }, to: "saber" },
    { from: "clara_code_review", when: "otherwise", to: "manual_review" },
    { from: "saber", when: { status: "failed" }, to: "manual_review" },
    { from: "saber", when: { status: "completed" }, to: "verify" },
    { from: "verify", when: { "output.final_verdict": "通过" }, to: null },
    { from: "verify", when: "otherwise", to: "failed", message: "最终校验未通过" },
    { from: "manual_review", when: { status: "completed" }, to: "failed", message: "自动推进已停止" },
  ],
};

function parseDevPipeline(): TemplateDraft {
  return parseTemplateBody(DEV_PIPELINE_BODY);
}

describe("parseTemplateBody", () => {
  it("解析 dev-pipeline：步骤 / 转移 / 模板级字段齐全", () => {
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
    expect(claraReview?.outputs).toEqual([
      { name: "verdict", format: { type: "enum", values: ["通过", "需修改", "需人工确认"] }, updateMode: "overwrite" },
      {
        name: "review_verdict",
        format: { type: "enum", values: ["通过", "需修改", "需人工确认"] },
        updateMode: "overwrite",
      },
    ]);
    expect(draft.deliverables).toEqual(["plan", "delivery_report"]);
    expect(draft.finalResponse).toEqual({ kind: "artifact", key: "delivery_report" });
    expect(draft.formatter).toEqual({ provider: "opencode", agent: null });
    expect(draft.transitions).toHaveLength(14);
  });

  it("human 步骤与终态目标：to null → end，to failed → failed", () => {
    const draft = parseTemplateBody({
      name: "free-judge",
      entry: "note",
      steps: {
        note: { type: "human", config: "请写明诉求" },
        judge: { provider: "opencode", config: "判断", outputs: [{ name: "verdict", format: { type: "enum", values: ["通过", "需修改"] } }] },
      },
      transitions: [
        { from: "note", when: { status: "completed" }, to: "judge" },
        { from: "judge", when: { "output.verdict": "通过" }, to: null },
      ],
    });
    expect(draft.steps[0].type).toBe("human");
    expect(draft.transitions[0].to).toEqual({ kind: "steps", ids: ["judge"] });
    expect(draft.transitions[1].to).toEqual({ kind: "end" });
  });

  it("操作符对象条件：in / contains_any 解析为值清单", () => {
    const draft = parseTemplateBody({
      name: "ops",
      entry: "a",
      steps: {
        a: { provider: "p", config: "x", outputs: [{ name: "r", format: { type: "object", fields: ["tags[]"] } }] },
      },
      transitions: [
        { from: "a", when: { "output.tags": { contains_any: ["风险", "安全"] }, status: { in: ["failed", "error"] } }, to: null },
      ],
    });
    const when = draft.transitions[0].when;
    expect(when.kind).toBe("conditions");
    if (when.kind === "conditions") {
      expect(when.conditions[0]).toEqual({ field: "output.tags", op: "contains_any", value: "", values: ["风险", "安全"] });
      expect(when.conditions[1]).toEqual({ field: "status", op: "in", value: "", values: ["failed", "error"] });
    }
  });
});

describe("serializeTemplateDraft", () => {
  it("往返一致：解析 → 序列化的 body 与原 body 语义等价", () => {
    const draft = parseDevPipeline();
    const body = serializeTemplateDraft(draft);
    // 转移本地 id 不参与序列化；其余字段逐项对照
    expect(body.name).toBe("dev-pipeline");
    expect(body.entry).toBe("archer");
    expect(body.deliverables).toEqual(["plan", "delivery_report"]);
    expect(body.final_response).toEqual({ artifact: "delivery_report" });
    expect(body.formatter).toEqual({ provider: "opencode" });
    const steps = body.steps as Record<string, Record<string, unknown>>;
    expect(steps.clara_review.outputs).toEqual([
      { name: "verdict", format: { type: "enum", values: ["通过", "需修改", "需人工确认"] } },
      { name: "review_verdict", format: { type: "enum", values: ["通过", "需修改", "需人工确认"] } },
    ]);
    expect(steps.archer.outputs).toEqual([{ name: "plan", format: "origin" }]); // overwrite 是缺省值，不落盘
    const transitions = body.transitions as Record<string, unknown>[];
    expect(transitions).toHaveLength(14);
    expect(transitions[12]).toEqual({ from: "verify", when: "otherwise", to: "failed", message: "最终校验未通过" });
    expect(transitions[11]).toEqual({ from: "verify", when: { "output.final_verdict": "通过" }, to: null });
  });

  it("步骤级 model：声明时落盘、null 缺省不落盘、human 声明保留为数据由服务端校验（Issue #79）", () => {
    const body = {
      name: "with-model",
      entry: "a",
      steps: {
        a: { provider: "p", config: "x", model: "acme/big" },
        b: { provider: "p", config: "y" },
        h: { type: "human", config: "等人工" },
      },
      transitions: [{ from: "a", when: "always", to: null }],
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

  it("不暴露的字段（format.instruction、未知扩展键）往返保留", () => {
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
      transitions: [{ from: "a", when: "always", to: null, custom_rule: "keep-me" }],
    };
    const roundTripped = serializeTemplateDraft(parseTemplateBody(body));
    expect(roundTripped.custom_top).toBe("stay");
    const steps = roundTripped.steps as Record<string, Record<string, unknown>>;
    expect(steps.a.unknown_step_field).toBe(42);
    const entry = steps.a.outputs as { format: Record<string, unknown> }[];
    expect(entry[0].format.instruction).toBe("调用 API 取证");
    expect(entry[0].format.max_length).toBe(100);
    const transitions = roundTripped.transitions as Record<string, unknown>[];
    expect(transitions[0].custom_rule).toBe("keep-me");
  });
});

describe("validateTemplate", () => {
  it("dev-pipeline 示例：无 error；缺 otherwise 给 warning，环不再提示（Issue #89）", () => {
    const issues = validateTemplate(parseDevPipeline());
    expect(issues.filter((issue) => issue.severity === "error")).toEqual([]);
    const warnings = issues.filter((issue) => issue.severity === "warning").map((issue) => issue.message);
    expect(warnings.some((message) => message.includes("no otherwise fallback"))).toBe(true);
    expect(warnings.some((message) => message.startsWith("cycle detected"))).toBe(false);
  });

  it("带返工环的模板：环是合法形态，只给缺 otherwise 提示（Issue #89）", () => {
    const draft = newTemplateDraft();
    draft.name = "rework";
    draft.entry = "design";
    draft.steps = [
      { id: "design", type: "agent", provider: "p", config: "设计", extraInputs: [], outputs: [], extra: {} },
      { id: "review", type: "agent", provider: "p", config: "审查", extraInputs: [], outputs: [{ name: "verdict", format: { type: "enum", values: ["通过", "需修改"] }, updateMode: "overwrite" }], extra: {} },
    ];
    draft.transitions = [
      { id: "t1", from: "design", when: { kind: "conditions", conditions: [{ field: "status", op: "match", value: "completed", values: [] }] }, to: { kind: "steps", ids: ["review"] }, maxLoops: 3, extra: {} },
      { id: "t2", from: "review", when: { kind: "conditions", conditions: [{ field: "output.verdict", op: "match", value: "需修改", values: [] }] }, to: { kind: "steps", ids: ["design"] }, maxLoops: 3, extra: {} },
      { id: "t3", from: "review", when: { kind: "conditions", conditions: [{ field: "output.verdict", op: "match", value: "通过", values: [] }] }, to: { kind: "end" }, extra: {} },
    ];
    const issues = validateTemplate(draft);
    expect(issues.filter((issue) => issue.severity === "error")).toEqual([]);
    const messages = issues
      .filter((issue) => issue.severity === "warning")
      .map((issue) => issue.message);
    expect(messages.length).toBeGreaterThan(0);
    expect(messages.every((message) => message.includes("no otherwise fallback"))).toBe(true);
    expect(messages.some((message) => message.startsWith("cycle detected"))).toBe(false);
  });

  it("超限：>16 步骤与 >64 转移是 error", () => {
    const draft = newTemplateDraft();
    draft.name = "overflow";
    for (let index = 0; index < 17; index += 1) {
      draft.steps.push({ id: `s${index}`, type: "agent", provider: "p", config: "x", extraInputs: [], outputs: [], extra: {} });
    }
    draft.entry = "s0";
    for (let index = 0; index < 65; index += 1) {
      draft.transitions.push({ id: `t${index}`, from: "s0", when: { kind: "always" }, to: { kind: "end" }, extra: {} });
    }
    const issues = validateTemplate(draft);
    expect(issues.some((issue) => issue.severity === "error" && issue.message.includes("step limit"))).toBe(true);
    expect(issues.some((issue) => issue.severity === "error" && issue.message.includes("transition limit"))).toBe(true);
  });

  it("结构与命名违例：空 config / 保留字步骤名 / entry 未声明 / 非法转移目标", () => {
    const draft = newTemplateDraft();
    draft.name = "bad";
    draft.entry = "ghost";
    draft.steps.push(
      { id: "main", type: "agent", provider: "p", config: "x", extraInputs: [], outputs: [], extra: {} },
      { id: "ok_step", type: "agent", provider: "p", config: "   ", extraInputs: [], outputs: [], extra: {} },
    );
    draft.transitions.push({ id: "t1", from: "ok_step", when: { kind: "always" }, to: { kind: "steps", ids: ["nope"] }, extra: {} });
    const issues = validateTemplate(draft);
    const errors = issues.filter((issue) => issue.severity === "error").map((issue) => issue.message);
    expect(errors.some((message) => message.includes('"main" is invalid'))).toBe(true);
    expect(errors.some((message) => message.includes("instruction (config) is required"))).toBe(true);
    expect(errors.some((message) => message.includes("entry step"))).toBe(true);
    expect(errors.some((message) => message.includes("not declared"))).toBe(true);
  });

  it("human 步骤声明 provider / json 契约 → error", () => {
    const draft = newTemplateDraft();
    draft.name = "human-bad";
    draft.entry = "h";
    draft.steps.push({
      id: "h",
      type: "human",
      provider: "opencode",
      config: "x",
      extraInputs: [],
      outputs: [{ name: "r", format: { type: "object", fields: ["a"] }, updateMode: "overwrite" }],
      extra: {},
    });
    const errors = validateTemplate(draft).filter((issue) => issue.severity === "error").map((issue) => issue.message);
    expect(errors.some((message) => message.includes("must not declare provider"))).toBe(true);
    expect(errors.some((message) => message.includes("enum / origin"))).toBe(true);
  });

  it("转移条件引用未声明的契约字段 → error", () => {
    const draft = parseTemplateBody({
      name: "cond",
      entry: "a",
      steps: { a: { provider: "p", config: "x" } },
      transitions: [{ from: "a", when: { "output.verdict": "通过" }, to: null }],
    });
    const errors = validateTemplate(draft).filter((issue) => issue.severity === "error").map((issue) => issue.message);
    expect(errors.some((message) => message.includes("not declared in its response requirement"))).toBe(true);
  });

  it("firstIssue：error 优先于 warning", () => {
    const draft = newTemplateDraft();
    const issues = validateTemplate(draft);
    const first = firstIssue(issues);
    expect(first?.severity).toBe("error");
  });
});

describe("transitionEdgeLabel / transitionRowSummary", () => {
  it("边标签：status 只显示值，output 显示 name=value，maxLoops 追加 ⟳n", () => {
    const draft = parseDevPipeline();
    const byFrom = (from: string) => draft.transitions.filter((transition) => transition.from === from);
    expect(transitionEdgeLabel(byFrom("archer")[0])).toBe("completed");
    expect(transitionEdgeLabel(byFrom("clara_review")[0])).toBe("verdict=需修改 · ⟳2");
    expect(transitionEdgeLabel(byFrom("clara_review")[3])).toBe("otherwise");
    expect(transitionRowSummary(byFrom("clara_review")[0])).toBe("verdict = 需修改 → archer ⟳2");
    expect(transitionRowSummary(byFrom("verify")[1])).toBe("otherwise → FAILED");
  });
});

describe("autoLayout", () => {
  it("确定性：同一草稿两次布局结果一致；END / FAILED 排在最后一列", () => {
    const draft = parseDevPipeline();
    const first = autoLayout(draft);
    const second = autoLayout(parseDevPipeline());
    expect(first).toEqual(second);
    // archer 是 entry，位于第一列最左
    expect(first.archer.x).toBe(56);
    // verify → null / failed，两个伪节点同列、上下叠放
    expect(first[END_NODE_ID].x).toBe(first[FAILED_NODE_ID].x);
    expect(first[FAILED_NODE_ID].y).toBe(first[END_NODE_ID].y + 116);
    // 链式深度：cody 在 clara_review 右侧一列
    expect(first.cody.x).toBe(first.clara_review.x + 248);
  });
});

describe("nextStepName", () => {
  it("取第一个未被占用的 step_N / human_N", () => {
    const draft = newTemplateDraft();
    draft.steps.push({ id: "step_1", type: "agent", provider: "p", config: "x", extraInputs: [], outputs: [], extra: {} });
    expect(nextStepName(draft, "agent")).toBe("step_2");
    expect(nextStepName(draft, "human")).toBe("human_1");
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
            { name: "opinion", format: "origin", consume: "once" },
            { name: "note", format: "origin" },
          ],
        },
      },
      transitions: [{ from: "a", when: { status: "completed" }, to: null }],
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
  it("解析：声明的值进草稿，非法值与缺省一律 undefined（缺省语义由服务端按 pause 处理）", () => {
    const declared = parseTemplateBody({
      name: "hr",
      entry: "a",
      steps: { a: { provider: "p", config: "c", on_human_request: "terminate" } },
      transitions: [{ from: "a", when: { status: "completed" }, to: null }],
    });
    expect(declared.steps.find((step) => step.id === "a")!.onHumanRequest).toBe("terminate");

    const invalid = parseTemplateBody({
      name: "hr2",
      entry: "a",
      steps: { a: { provider: "p", config: "c", on_human_request: "wait" } },
      transitions: [{ from: "a", when: { status: "completed" }, to: null }],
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
      outputs: [],
      extra: {},
    });
    const unsetBody = serializeTemplateDraft(unset);
    const unsetSteps = unsetBody.steps as Record<string, Record<string, unknown>>;
    expect("on_human_request" in unsetSteps.a).toBe(false);
  });

  it("human 步骤声明 on_human_request → error（与后端校验对齐）", () => {
    const draft = newTemplateDraft();
    draft.name = "human-hr";
    draft.entry = "h";
    draft.steps.push({
      id: "h",
      type: "human",
      config: "x",
      extraInputs: [],
      outputs: [],
      extra: {},
      onHumanRequest: "pause",
    });
    const errors = validateTemplate(draft).filter((issue) => issue.severity === "error").map((issue) => issue.message);
    expect(errors.some((message) => message.includes("on_human_request"))).toBe(true);
  });
});

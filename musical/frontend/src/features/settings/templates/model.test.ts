import { describe, expect, it } from "vitest";

import {
  autoLayout,
  branchEdgeLabel,
  END_NODE_ID,
  newStepDraft,
  newTemplateDraft,
  nextStepName,
  parseTemplateBody,
  routingTables,
  serializeTemplateDraft,
  stepTargets,
  type BranchDraft,
  type TemplateDraft,
} from "./model";
import { firstIssue } from "./useTemplateValidation";

// v3（#134）：路由表挂结果上。素材对齐 templates.md §10 的 dev-pipeline 新形态。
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
      routing: [{ when: true, to: "clara_review" }],
    },
    clara_review: {
      provider: "opencode",
      agent: "clara",
      extra_inputs: ["plan"],
      config: "请审阅该方案",
      outputs: [
        {
          name: "verdict",
          format: { type: "enum", values: ["通过", "需修改", "需人工确认"] },
          routing: [
            { when: "需修改", to: "archer" },
            { when: "通过", to: "cody" },
            { when: "需人工确认", to: "manual_review" },
          ],
        },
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
      outputs: [
        {
          name: "code_verdict",
          format: { type: "enum", values: ["通过", "需修改", "需人工确认"] },
          routing: [
            { when: "需修改", to: "cody" },
            { when: "通过", to: "saber" },
            { when: "otherwise", to: "manual_review" },
          ],
        },
      ],
    },
    saber: {
      provider: "opencode",
      agent: "saber",
      config: "完成分支提交与 MR 流程",
      outputs: [{ name: "delivery_report", format: "origin" }],
      routing: [{ when: true, to: "verify" }],
    },
    verify: {
      provider: "opencode",
      agent: "saber",
      config: "执行最终验证",
      outputs: [
        {
          name: "final_verdict",
          format: { type: "enum", values: ["通过", "不通过"] },
          routing: [
            { when: "通过", to: "end" },
            { when: "不通过", to: "manual_review" },
          ],
        },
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
  it("解析 dev-pipeline：步骤 / 路由表 / 模板级字段齐全", () => {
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
    expect(claraReview?.outputs[0].routing).toHaveLength(3);
    expect(claraReview?.outputs[0].routing?.[0].to).toEqual({ kind: "steps", ids: ["archer"] });
    expect(draft.deliverables).toEqual(["plan", "delivery_report"]);
    expect(draft.finalResponse).toEqual({ kind: "artifact", key: "delivery_report" });
    expect(draft.formatter).toEqual({ provider: "opencode", agent: null });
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
          outputs: [
            { name: "verdict", format: { type: "enum", values: ["通过", "需修改"] }, routing: [{ when: "通过", to: "end" }] },
          ],
        },
      },
    });
    expect(draft.steps[0].type).toBe("human");
    expect(draft.steps[0].routing[0].to).toEqual({ kind: "steps", ids: ["judge"] });
    expect(draft.steps[1].outputs[0].routing?.[0].to).toEqual({ kind: "end" });
  });

  it("分支条件形态：裸字面量 / in / contains / contains_any / true / otherwise", () => {
    const draft = parseTemplateBody({
      name: "ops",
      entry: "a",
      steps: {
        a: {
          provider: "p",
          config: "x",
          outputs: [
            { name: "v", format: { type: "enum", values: ["通过", "需修改"] }, routing: [
              { when: "通过", to: "end" },
              { when: { in: ["通过", "需修改"] }, to: "end", continue: true },
              { when: true, to: "b", continue: true },
              { when: "otherwise", to: "end" },
            ] },
            { name: "tags", format: { type: "list", items: { type: "string" } }, routing: [
              { when: { contains: "风险" }, to: "b" },
              { when: { contains_any: ["风险", "安全"] }, to: "end" },
            ] },
          ],
        },
        b: { provider: "p", config: "y" },
      },
    });
    const vRouting = draft.steps[0].outputs[0].routing!;
    expect(vRouting[0].when).toEqual({ kind: "value", op: "match", value: "通过", values: [] });
    expect(vRouting[1].when).toEqual({ kind: "value", op: "in", value: "", values: ["通过", "需修改"] });
    expect(vRouting[2].when).toEqual({ kind: "true" });
    expect(vRouting[3].when).toEqual({ kind: "otherwise" });
    expect(vRouting[1].continue).toBe(true);
    const tagsRouting = draft.steps[0].outputs[1].routing!;
    expect(tagsRouting[0].when).toEqual({ kind: "value", op: "contains", value: "风险", values: [] });
    expect(tagsRouting[1].when).toEqual({ kind: "value", op: "contains_any", value: "", values: ["风险", "安全"] });
  });

  it("loop_count_detector 步骤：扁平 watch/limit 解析，无 outputs 声明", () => {
    const draft = parseTemplateBody({
      name: "loop",
      entry: "review",
      steps: {
        review: { provider: "p", config: "审查" },
        loop_check: {
          type: "loop_count_detector",
          watch: "review",
          limit: 3,
          routing: [{ when: "true", to: "human" }],
        },
        human: { type: "human", config: "确认" },
      },
    });
    const check = draft.steps.find((step) => step.id === "loop_check")!;
    expect(check.type).toBe("loop_count_detector");
    expect(check.detector).toEqual({ watch: "review", limit: 3 });
    expect(check.outputs).toEqual([]);
    // detector 的 step.routing 按隐式二值表解释（名 = 步骤 id）
    expect(routingTables(check).map((table) => table.result)).toEqual(["loop_check"]);
  });
});

describe("serializeTemplateDraft", () => {
  it("往返一致：解析 → 序列化的 body 与原 body 语义等价", () => {
    const draft = parseDevPipeline();
    const body = serializeTemplateDraft(draft);
    expect(body.name).toBe("dev-pipeline");
    expect(body.entry).toBe("archer");
    expect(body.deliverables).toEqual(["plan", "delivery_report"]);
    expect(body.final_response).toEqual({ artifact: "delivery_report" });
    expect(body.formatter).toEqual({ provider: "opencode" });
    const steps = body.steps as Record<string, Record<string, unknown>>;
    expect(steps.archer.routing).toEqual([{ when: true, to: "clara_review" }]);
    expect(steps.archer.outputs).toEqual([{ name: "plan", format: "origin" }]); // overwrite 是缺省值，不落盘
    const clara = steps.clara_review.outputs as Record<string, unknown>[];
    expect(clara[0].routing).toEqual([
      { when: "需修改", to: "archer" },
      { when: "通过", to: "cody" },
      { when: "需人工确认", to: "manual_review" },
    ]);
    expect(steps.verify.outputs).toEqual([
      {
        name: "final_verdict",
        format: { type: "enum", values: ["通过", "不通过"] },
        routing: [
          { when: "通过", to: "end" },
          { when: "不通过", to: "manual_review" },
        ],
      },
    ]);
  });

  it("loop_count_detector 序列化：扁平 watch/limit 落盘，不写 config 与 outputs", () => {
    const draft = newTemplateDraft();
    draft.name = "loop";
    draft.entry = "review";
    draft.steps.push({ id: "review", type: "agent", provider: "p", config: "审查", extraInputs: [], routing: [], outputs: [], extra: {} });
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
    };
    const roundTripped = serializeTemplateDraft(parseTemplateBody(body));
    expect(roundTripped.custom_top).toBe("stay");
    const steps = roundTripped.steps as Record<string, Record<string, unknown>>;
    expect(steps.a.unknown_step_field).toBe(42);
    const entry = steps.a.outputs as { format: Record<string, unknown> }[];
    expect(entry[0].format.instruction).toBe("调用 API 取证");
    expect(entry[0].format.max_length).toBe(100);
  });
});

describe("firstIssue（服务端校验结果的展示取值）", () => {
  it("error 优先于 warning；空结果返回 null", () => {
    expect(firstIssue({ errors: ["步骤 a: config 必填"], warnings: ["步骤 a 的结果 v 分支未覆盖取值"] })).toBe("步骤 a: config 必填");
    expect(firstIssue({ errors: [], warnings: ["步骤 a 的结果 v 分支未覆盖取值"] })).toBe("步骤 a 的结果 v 分支未覆盖取值");
    expect(firstIssue({ errors: [], warnings: [] })).toBe(null);
    expect(firstIssue(null)).toBe(null);
  });
});

describe("routingTables / stepTargets / branchEdgeLabel", () => {
  it("评估序：response 表先、条目表按声明序；目标汇总", () => {
    const draft = parseDevPipeline();
    const clara = draft.steps.find((step) => step.id === "clara_review")!;
    expect(routingTables(clara).map((table) => table.result)).toEqual(["verdict"]);
    const archer = draft.steps.find((step) => step.id === "archer")!;
    expect(routingTables(archer).map((table) => table.result)).toEqual(["response"]);
    expect(stepTargets(clara)).toEqual(["archer", "cody", "manual_review"]);
    expect(stepTargets(archer)).toEqual(["clara_review"]);
  });

  it("边标签：值条件带结果名前缀，true 显示 always，otherwise 原样", () => {
    const branch = (when: BranchDraft["when"]): BranchDraft => ({ id: "b", when, to: { kind: "end" } });
    expect(branchEdgeLabel("verdict", branch({ kind: "value", op: "match", value: "通过", values: [] }))).toBe("verdict=通过");
    expect(branchEdgeLabel("verdict", branch({ kind: "value", op: "in", value: "", values: ["通过", "需修改"] }))).toBe("verdict in 通过/需修改");
    expect(branchEdgeLabel("tags", branch({ kind: "value", op: "contains", value: "风险", values: [] }))).toBe("tags ∋ 风险");
    expect(branchEdgeLabel("response", branch({ kind: "true" }))).toBe("always");
    expect(branchEdgeLabel("response", branch({ kind: "otherwise" }))).toBe("otherwise");
    expect(branchEdgeLabel("response", { ...branch({ kind: "true" }), continue: true })).toBe("always ·→");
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
    draft.steps.push({ id: "step_1", type: "agent", provider: "p", config: "x", extraInputs: [], routing: [], outputs: [], extra: {} });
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
            { name: "opinion", format: "origin", consume: "once" },
            { name: "note", format: "origin" },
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

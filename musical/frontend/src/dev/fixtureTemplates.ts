// U8 像素对比的模板 fixture 数据（仅 DEV 构建）：复刻设计稿示例模板内容。
// 协议 v4（GitLab #151）：路由单表挂在步骤上（when = true / otherwise /
// routingCondition 原子合取）；条目只有结构声明（origin / via / 条目级 routing
// 已删除）；deliverables 已删除，原文走内置条目 <step_id>.step_response。
// dev-pipeline 取自 templates.md §10 示例（12 条规则）；free-judge 取自 §7.3；
// demo 取自 §1；code-review 为凑齐设计稿四行列表的构造数据。

export const FIXTURE_DEV_PIPELINE_BODY = {
  name: "dev-pipeline",
  entry: "archer",
  final_response: { artifact: "plan" }, // 人工旁路（manual_review 直接收尾）不经 saber——delivery_report 不在全部成功路径上，改取入口条目
  formatter: { provider: "opencode" },
  steps: {
    archer: {
      provider: "opencode",
      agent: "archer",
      config: "请完成方案设计：完整方案写入 .opencode/plans/ 目录，回复中给出方案摘要与文档路径。若「输入信息」含审查意见，请按意见修订方案。",
      outputs: [{ name: "plan", format: { type: "string" } }],
      routing: [{ when: true, to: "clara_review" }],
    },
    clara_review: {
      provider: "opencode",
      agent: "clara",
      extra_inputs: ["plan"],
      config: "「输入信息」中的 plan 是一份设计方案（内含方案摘要与文档路径，需要全文时自行读取文档）。请审阅该方案，给出结论与修改意见。",
      outputs: [
        { name: "verdict", format: { type: "enum", values: ["通过", "需修改", "需人工确认"] } },
        { name: "review_verdict", format: { type: "enum", values: ["通过", "需修改", "需人工确认"] } },
      ],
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
      config: "「输入信息」给出了最新方案的摘要与文档路径，请读取文档后按方案实施开发与自测。若含代码审查意见，请按意见修改代码。",
      routing: [{ when: true, to: "clara_code_review" }],
    },
    clara_code_review: {
      provider: "opencode",
      agent: "clara",
      config: "请 review 当前分支相对 main 的全部代码改动，给出结论与修改意见。",
      outputs: [{ name: "code_verdict", format: { type: "enum", values: ["通过", "需修改", "需人工确认"] } }],
      routing: [
        { when: [{ output: "code_verdict", op: "match", value: "需修改" }], to: "cody" },
        { when: [{ output: "code_verdict", op: "match", value: "通过" }], to: "saber" },
        { when: [{ output: "code_verdict", op: "match", value: "需人工确认" }], to: "manual_review" },
      ],
    },
    saber: {
      provider: "opencode",
      agent: "saber",
      config: "开发已完成并通过代码审查。请完成分支提交与 MR 流程，并输出交付说明。",
      outputs: [{ name: "delivery_report", format: { type: "string" } }],
      routing: [{ when: true, to: "verify" }],
    },
    verify: {
      provider: "opencode",
      agent: "saber",
      config: "请执行最终验证：运行构建与全部测试，确认交付可用。",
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
      config: "本次工作流已停止自动推进，进入人工确认环节。请汇总当前各步骤进展、已有方案与需人工确认的事项，输出情况说明。",
      routing: [{ when: true, to: "end" }],
    },
  },
};

export const FIXTURE_CODE_REVIEW_BODY = {
  name: "code-review",
  entry: "review",
  steps: {
    review: {
      provider: "opencode",
      agent: "clara",
      config: "请 review 当前分支相对 main 的全部代码改动，给出结论与修改意见。",
      outputs: [{ name: "code_verdict", format: { type: "enum", values: ["通过", "需修改", "需人工确认"] } }],
      routing: [
        { when: [{ output: "code_verdict", op: "match", value: "需修改" }], to: "fix" },
        { when: [{ output: "code_verdict", op: "match", value: "通过" }], to: "verify" },
        { when: "otherwise", to: "report" },
      ],
    },
    fix: {
      provider: "opencode",
      agent: "cody",
      config: "请按审查意见修改代码。",
      routing: [{ when: true, to: "review" }],
    },
    verify: {
      provider: "opencode",
      agent: "saber",
      config: "请执行最终验证：运行构建与全部测试。",
      outputs: [{ name: "final_verdict", format: { type: "enum", values: ["通过", "不通过"] } }],
      routing: [
        { when: [{ output: "final_verdict", op: "match", value: "通过" }], to: "report" },
        { when: [{ output: "final_verdict", op: "match", value: "不通过" }], to: "fix" },
      ],
    },
    report: {
      provider: "opencode",
      agent: "saber",
      config: "输出交付说明。",
      outputs: [{ name: "delivery_report", format: { type: "string" } }],
    },
  },
};

export const FIXTURE_FREE_JUDGE_BODY = {
  name: "free-judge",
  entry: "note",
  steps: {
    note: { type: "human", config: "请写明诉求", routing: [{ when: true, to: "judge" }] },
    judge: {
      provider: "opencode",
      extra_inputs: ["note.step_response"],
      config: "请判断诉求能否自动处理",
      outputs: [{ name: "verdict", format: { type: "enum", values: ["通过", "需修改"] } }],
      routing: [
        { when: [{ output: "verdict", op: "match", value: "需修改" }], to: "fix" },
        { when: [{ output: "verdict", op: "match", value: "通过" }], to: "end" },
      ],
    },
    fix: { provider: "opencode", config: "请修复" },
  },
};

export const FIXTURE_DEMO_BODY = {
  name: "demo",
  entry: "a",
  steps: {
    a: {
      provider: "opencode",
      config: "请复述用户的问题，并给出你打算怎么做。",
      routing: [{ when: true, to: "end" }],
    },
  },
};

// Inspector 下拉选项源（S3.3.1 定稿口径：PROVIDER opencode / AGENT clara /
// THOUGHT default）：dev-pipeline 用到的四个 agent + 五档 thought level。
export const FIXTURE_CANVAS_METADATA: import("../lib/api/types").MetadataEnvelope = {
  baton_version: "1.0.0",
  generated_at: "2026-10-25T14:00:00",
  providers: [
    {
      provider: "opencode",
      ok: true,
      agent: { name: "OpenCode", version: "2.0.18" },
      scope: { mode: "global", workdir: null },
      duration_ms: 1200,
      models: [],
      agents: [
        { id: "archer", name: "archer", kind: "primary", description: "", source: "fixture" },
        { id: "clara", name: "clara", kind: "primary", description: "", source: "fixture" },
        { id: "cody", name: "cody", kind: "subagent", description: "", source: "fixture" },
        { id: "saber", name: "saber", kind: "subagent", description: "", source: "fixture" },
      ],
      skills: [],
      commands: [],
      thought_levels: [
        { value: "default", name: "default", source: "fixture" },
        { value: "low", name: "low", source: "fixture" },
        { value: "medium", name: "medium", source: "fixture" },
        { value: "high", name: "high", source: "fixture" },
        { value: "xhigh", name: "xhigh", source: "fixture" },
      ],
    },
  ],
};

// U8 像素对比的模板 fixture 数据（仅 DEV 构建）：复刻设计稿示例模板内容。
// dev-pipeline 取自 templates.md §10 示例，并补一条 saber 的 otherwise 兜底
// （S3.2 / S3.3 定稿图 RULES = 15 / 64、状态栏 15 TRANSITIONS 的口径）；
// free-judge 取自 §7.3；demo 取自 §1；code-review 为凑齐设计稿四行列表的构造数据。

export const FIXTURE_DEV_PIPELINE_BODY = {
  name: "dev-pipeline",
  entry: "archer",
  deliverables: ["plan", "delivery_report"],
  final_response: { artifact: "delivery_report" },
  formatter: { provider: "opencode" },
  steps: {
    archer: {
      provider: "opencode",
      agent: "archer",
      config: "请完成方案设计：完整方案写入 .opencode/plans/ 目录，回复中给出方案摘要与文档路径。若上一步骤输出是审查意见，请按意见修订方案。",
      outputs: [{ name: "plan", format: "origin", update_mode: "overwrite" }],
    },
    clara_review: {
      provider: "opencode",
      agent: "clara",
      extra_inputs: ["plan"],
      config: "上一步骤输出是一份设计方案（「额外补充的信息」段给出了方案摘要与文档路径，需要全文时自行读取文档）。请审阅该方案，给出结论与修改意见。",
      outputs: [
        { name: "verdict", format: { type: "enum", values: ["通过", "需修改", "需人工确认"] } },
        { name: "review_verdict", format: { type: "enum", values: ["通过", "需修改", "需人工确认"] } },
      ],
    },
    cody: {
      provider: "opencode",
      agent: "cody",
      extra_inputs: ["plan"],
      config: "「额外补充的信息」段给出了最新方案的摘要与文档路径，请读取文档后按方案实施开发与自测。若上一步骤输出是代码审查意见，请按意见修改代码。",
    },
    clara_code_review: {
      provider: "opencode",
      agent: "clara",
      config: "请 review 当前分支相对 main 的全部代码改动，给出结论与修改意见。",
      outputs: [{ name: "code_verdict", format: { type: "enum", values: ["通过", "需修改", "需人工确认"] } }],
    },
    saber: {
      provider: "opencode",
      agent: "saber",
      config: "开发已完成并通过代码审查。请完成分支提交与 MR 流程，并输出交付说明。",
      outputs: [{ name: "delivery_report", format: "origin" }],
    },
    verify: {
      provider: "opencode",
      agent: "saber",
      config: "请执行最终验证：运行构建与全部测试，确认交付可用。",
      outputs: [{ name: "final_verdict", format: { type: "enum", values: ["通过", "不通过"] } }],
    },
    manual_review: {
      provider: "opencode",
      agent: "saber",
      extra_inputs: ["plan"],
      config: "本次工作流已停止自动推进，进入人工确认环节。请汇总当前各步骤进展、已有方案与需人工确认的事项，输出情况说明。",
    },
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
    { from: "clara_code_review", when: { "output.code_verdict": "需人工确认" }, to: "manual_review" },
    { from: "clara_code_review", when: "otherwise", to: "manual_review" },
    { from: "saber", when: { status: "failed" }, to: "manual_review" },
    { from: "saber", when: { status: "completed" }, to: "verify" },
    { from: "verify", when: { "output.final_verdict": "通过" }, to: null },
    { from: "verify", when: "otherwise", to: "failed", message: "最终校验未通过" },
    { from: "manual_review", when: { status: "completed" }, to: "failed", message: "自动推进已停止，已由人工汇报步骤汇总进展，转入人工处理" },
  ],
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
    },
    fix: { provider: "opencode", agent: "cody", config: "请按审查意见修改代码。" },
    verify: {
      provider: "opencode",
      agent: "saber",
      config: "请执行最终验证：运行构建与全部测试。",
      outputs: [{ name: "final_verdict", format: { type: "enum", values: ["通过", "不通过"] } }],
    },
    report: {
      provider: "opencode",
      agent: "saber",
      config: "输出交付说明。",
      outputs: [{ name: "delivery_report", format: "origin" }],
    },
  },
  transitions: [
    { from: "review", when: { "output.verdict": "需修改" }, to: "fix", max_loops: 2 },
    { from: "review", when: { "output.verdict": "通过" }, to: "verify" },
    { from: "review", when: "otherwise", to: "report" },
    { from: "fix", when: { status: "completed" }, to: "review" },
    { from: "verify", when: { "output.final_verdict": "通过" }, to: "report" },
    { from: "verify", when: { "output.final_verdict": "不通过" }, to: "fix" },
    { from: "verify", when: "otherwise", to: "report" },
    { from: "report", when: { status: "completed" }, to: null },
  ],
};

export const FIXTURE_FREE_JUDGE_BODY = {
  name: "free-judge",
  entry: "note",
  steps: {
    note: { type: "human", config: "请写明诉求" },
    judge: {
      provider: "opencode",
      config: "请判断诉求能否自动处理",
      outputs: [{ name: "verdict", format: { type: "enum", values: ["通过", "需修改"] } }],
    },
    fix: { provider: "opencode", config: "请修复" },
  },
  transitions: [
    { from: "note", when: { status: "completed" }, to: "judge" },
    { from: "judge", when: { "output.verdict": "需修改" }, to: "fix" },
    { from: "judge", when: { "output.verdict": "通过" }, to: null },
    { from: "fix", when: { status: "completed" }, to: null },
  ],
};

export const FIXTURE_DEMO_BODY = {
  name: "demo",
  entry: "a",
  steps: {
    a: { provider: "opencode", config: "请复述用户的问题，并给出你打算怎么做。", outputs: [{ name: "out", format: "origin" }] },
  },
  transitions: [{ from: "a", when: { status: "completed" }, to: null }],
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

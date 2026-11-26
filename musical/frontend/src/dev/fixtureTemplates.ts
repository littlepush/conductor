






export const FIXTURE_DEV_PIPELINE_BODY = {
  name: "dev-pipeline",
  entry: "archer",
  final_response: { artifact: "plan" },
  formatter: { provider: "opencode" },
  steps: {
    archer: {
      provider: "opencode",
      agent: "archer",
      config:
        "Write the completed plan to .opencode/plans/. Include the implementation scope and verification steps. Use the provided input without changing its meaning.",
      outputs: [{ name: "plan", format: { type: "string" } }],
      routing: [{ when: true, to: "clara_review" }],
    },
    clara_review: {
      provider: "opencode",
      agent: "clara",
      extra_inputs: ["plan"],
      config:
        "Review the plan from the input, including the implementation scope and verification steps. Return a clear verdict and actionable comments.",
      outputs: [
        { name: "verdict", format: { type: "enum", values: ["approve", "request changes", "needs human confirmation"] } },
        {
          name: "review_verdict",
          format: { type: "enum", values: ["approve", "request changes", "needs human confirmation"] },
        },
      ],
      routing: [
        { when: [{ output: "verdict", op: "match", value: "request changes" }], to: "archer" },
        { when: [{ output: "verdict", op: "match", value: "approve" }], to: "cody" },
        { when: [{ output: "verdict", op: "match", value: "needs human confirmation" }], to: "manual_review" },
      ],
    },
    cody: {
      provider: "opencode",
      agent: "cody",
      extra_inputs: ["plan"],
      config:
        "Implement the approved plan from the input. Read the plan before changing code and run the specified checks. If the plan is incomplete, explain what is missing.",
      routing: [{ when: true, to: "clara_code_review" }],
    },
    clara_code_review: {
      provider: "opencode",
      agent: "clara",
      config: "Review the current changes against the plan. Return a clear verdict and actionable comments.",
      outputs: [
        {
          name: "code_verdict",
          format: { type: "enum", values: ["approve", "request changes", "needs human confirmation"] },
        },
      ],
      routing: [
        { when: [{ output: "code_verdict", op: "match", value: "request changes" }], to: "cody" },
        { when: [{ output: "code_verdict", op: "match", value: "approve" }], to: "saber" },
        { when: [{ output: "code_verdict", op: "match", value: "needs human confirmation" }], to: "manual_review" },
      ],
    },
    saber: {
      provider: "opencode",
      agent: "saber",
      config: "Development is complete and the code review passed. Commit and push the branch, then provide a delivery summary.",
      outputs: [{ name: "delivery_report", format: { type: "string" } }],
      routing: [{ when: true, to: "verify" }],
    },
    verify: {
      provider: "opencode",
      agent: "saber",
      config: "Run the final verification: build the project and run all tests, then confirm that it is ready.",
      outputs: [{ name: "final_verdict", format: { type: "enum", values: ["approve", "reject"] } }],
      routing: [
        { when: [{ output: "final_verdict", op: "match", value: "approve" }], to: "end" },
        { when: [{ output: "final_verdict", op: "match", value: "reject" }], to: "manual_review" },
      ],
    },
    manual_review: {
      provider: "opencode",
      agent: "saber",
      extra_inputs: ["plan"],
      config: "The workflow has stopped automatic execution and now requires human confirmation. Summarize each step, the current plan, and every decision that needs confirmation.",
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
      config: "Review all changes on the current branch relative to main and provide a result with actionable feedback.",
      outputs: [{ name: "code_verdict", format: { type: "enum", values: ["approve", "requires changes", "needs human confirmation"] } }],
      routing: [
        { when: [{ output: "code_verdict", op: "match", value: "requires changes" }], to: "fix" },
        { when: [{ output: "code_verdict", op: "match", value: "approve" }], to: "verify" },
        { when: "otherwise", to: "report" },
      ],
    },
    fix: {
      provider: "opencode",
      agent: "cody",
      config: "Apply the review feedback.",
      routing: [{ when: true, to: "review" }],
    },
    verify: {
      provider: "opencode",
      agent: "saber",
      config: "Run the final verification: build the project and run all tests.",
      outputs: [{ name: "final_verdict", format: { type: "enum", values: ["approve", "reject"] } }],
      routing: [
        { when: [{ output: "final_verdict", op: "match", value: "approve" }], to: "report" },
        { when: [{ output: "final_verdict", op: "match", value: "reject" }], to: "fix" },
      ],
    },
    report: {
      provider: "opencode",
      agent: "saber",
      config: "output delivery description.",
      outputs: [{ name: "delivery_report", format: { type: "string" } }],
    },
  },
};

export const FIXTURE_FREE_JUDGE_BODY = {
  name: "free-judge",
  entry: "note",
  steps: {
    note: { type: "human", config: "please state the request", routing: [{ when: true, to: "judge" }] },
    judge: {
      provider: "opencode",
      extra_inputs: ["note.step_response"],
      config: "Determine whether the request can be handled automatically.",
      outputs: [{ name: "verdict", format: { type: "enum", values: ["approve", "requires changes"] } }],
      routing: [
        { when: [{ output: "verdict", op: "match", value: "requires changes" }], to: "fix" },
        { when: [{ output: "verdict", op: "match", value: "approve" }], to: "end" },
      ],
    },
    fix: { provider: "opencode", config: "please fix" },
  },
};

export const FIXTURE_DEMO_BODY = {
  name: "demo",
  entry: "a",
  steps: {
    a: {
      provider: "opencode",
      config: "Restate the user's question and explain how you plan to handle it.",
      routing: [{ when: true, to: "end" }],
    },
  },
};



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

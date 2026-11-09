// modelOptions 测试（Issue #88：步骤检查器 Model 下拉与输入框统一口径）：
// - label 走共享 buildModelOptions 的友好模型名，账户重名条目按模型分组；
// - 当前值不在清单里时并入首个选项（保留 Issue #79 的既有行为）；
// - metadata 缺失时只有并入的当前值。

import { describe, expect, it } from "vitest";

import type { MetadataAgentEntry, MetadataEnvelope, MetadataModelEntry } from "../../../lib/api/types";
import { agentOptions, modelOptions } from "./options";

function envelopeWith(models: MetadataModelEntry[], agents: MetadataAgentEntry[] = []): MetadataEnvelope {
  return {
    baton_version: "0.0.0",
    generated_at: "",
    providers: [
      {
        provider: "zcode",
        ok: true,
        agent: null,
        scope: { mode: "global", workdir: null },
        duration_ms: null,
        models,
        agents,
      },
    ],
  };
}

function modelEntry(id: string, name: string): MetadataModelEntry {
  return { id, provider_id: "p", model_id: id, name, variants: [], source: "test" };
}

describe("modelOptions 步骤级模型下拉选项", () => {
  it("账户重名条目走分组：label 为友好模型名，组头为模型名，套餐进 hint", () => {
    const metadata = envelopeWith([
      modelEntry("account:plan-a/glm-5.3", "GLM 5.3"),
      modelEntry("account:plan-b/glm-5.3", "GLM 5.3"),
    ]);
    const options = modelOptions(metadata, "zcode", null);
    expect(options.map((option) => option.label)).toEqual(["GLM 5.3", "GLM 5.3"]);
    expect(options[0]?.group).toBe("glm-5.3");
    expect(options[0]?.hint).toBe("account:plan-a");
    expect(options[1]?.group).toBe("glm-5.3");
  });

  it("条目无重名时平铺展示，不加分组", () => {
    const metadata = envelopeWith([modelEntry("glm-4.6", "GLM 4.6")]);
    const options = modelOptions(metadata, "zcode", null);
    expect(options).toEqual([{ value: "glm-4.6", label: "GLM 4.6" }]);
  });

  it("当前值不在清单里时并入首个选项（保留原始 id 展示）", () => {
    const metadata = envelopeWith([modelEntry("glm-4.6", "GLM 4.6")]);
    const options = modelOptions(metadata, "zcode", "account:legacy/old-model");
    expect(options[0]).toEqual({ value: "account:legacy/old-model", label: "account:legacy/old-model" });
    expect(options).toHaveLength(2);
  });

  it("metadata 缺失时只返回并入的当前值", () => {
    expect(modelOptions(null, "zcode", "glm-4.6")).toEqual([{ value: "glm-4.6", label: "glm-4.6" }]);
    expect(modelOptions(null, "zcode", null)).toEqual([]);
  });
});

describe("agentOptions 步骤 agent 下拉选项（Issue #90）", () => {
  const agents: MetadataAgentEntry[] = [
    { id: "default", name: "Default", kind: "primary", description: "", source: "test" },
    { id: "yolo", name: "YOLO", kind: "primary", description: "", source: "test" },
  ];

  it("值为 metadata 条目 id，label 为显示名（运行期 --agent 只认 id）", () => {
    const options = agentOptions(envelopeWith([], agents), "zcode", null);
    expect(options).toEqual([
      { value: "default", label: "Default" },
      { value: "yolo", label: "YOLO" },
    ]);
  });

  it("当前值不在 id 清单（如历史数据残留的显示名）时并入首个选项", () => {
    const options = agentOptions(envelopeWith([], agents), "zcode", "YOLO");
    expect(options[0]).toEqual({ value: "YOLO", label: "YOLO" });
    expect(options).toHaveLength(3);
  });

  it("当前值命中 id 清单时不重复并入", () => {
    const options = agentOptions(envelopeWith([], agents), "zcode", "yolo");
    expect(options).toHaveLength(2);
  });

  it("metadata 缺失时只返回并入的当前值", () => {
    expect(agentOptions(null, "zcode", "yolo")).toEqual([{ value: "yolo", label: "yolo" }]);
    expect(agentOptions(null, "zcode", null)).toEqual([]);
  });
});

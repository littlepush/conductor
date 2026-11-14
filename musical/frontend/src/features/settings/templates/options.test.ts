// options.ts 测试（Issue #88 model 统一 / Issue #207 provider / agent / thought 统一）：
// - model：label 走共享 buildModelOptions 的友好模型名，账户重名条目按模型分组；
// - provider：采集失败条目禁用、当前值并入（与输入区同口径）；
// - agent：候选只含 primary 条目（subagent 不进），值为 metadata 条目 id、
//   label 为显示名，当前值不在清单里时并入；
// - thought：label = 档位显示名（与输入区同口径），当前值并入；
// - metadata 缺失时只有并入的当前值。

import { describe, expect, it } from "vitest";

import type {
  MetadataAgentEntry,
  MetadataEnvelope,
  MetadataModelEntry,
  MetadataThoughtLevelEntry,
} from "../../../lib/api/types";
import { agentOptions, modelOptions, providerOptions, thoughtOptions } from "./options";

function envelopeWith(
  models: MetadataModelEntry[],
  agents: MetadataAgentEntry[] = [],
  thoughtLevels: MetadataThoughtLevelEntry[] = [],
): MetadataEnvelope {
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
        thought_levels: thoughtLevels,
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

describe("providerOptions 步骤 provider 下拉选项（Issue #207，与输入区同口径）", () => {
  it("采集失败的条目标记为禁用，可看不可选", () => {
    const metadata = envelopeWith([], [], []);
    metadata.providers[0]!.ok = false;
    metadata.providers.push({
      provider: "codex",
      ok: true,
      agent: null,
      scope: { mode: "global", workdir: null },
      duration_ms: null,
    });
    const options = providerOptions(metadata, undefined);
    expect(options.find((option) => option.value === "zcode")).toEqual({
      value: "zcode",
      label: "zcode",
      disabled: true,
    });
    expect(options.find((option) => option.value === "codex")).toEqual({
      value: "codex",
      label: "codex",
      disabled: false,
    });
  });

  it("当前值不在清单里时并入首个选项", () => {
    const options = providerOptions(envelopeWith([], [], []), "ghost");
    expect(options[0]).toEqual({ value: "ghost", label: "ghost" });
  });
});

describe("agentOptions 步骤 agent 下拉选项（Issue #90 / #207）", () => {
  const agents: MetadataAgentEntry[] = [
    { id: "default", name: "Default", kind: "primary", description: "", source: "test" },
    { id: "yolo", name: "YOLO", kind: "primary", description: "", source: "test" },
    { id: "explore", name: "Explore", kind: "subagent", description: "", source: "test" },
  ];

  it("值为 metadata 条目 id，label 为显示名（运行期 --agent 只认 id）", () => {
    const options = agentOptions(envelopeWith([], agents), "zcode", null);
    expect(options).toEqual([
      { value: "default", label: "Default" },
      { value: "yolo", label: "YOLO" },
    ]);
  });

  it("subagent 条目不进候选（传给 baton 会被退出码 2 拒绝，与输入区同口径）", () => {
    const options = agentOptions(envelopeWith([], agents), "zcode", null);
    expect(options.some((option) => option.value === "explore")).toBe(false);
  });

  it("当前值不在 id 清单（如历史数据残留的显示名）时并入首个选项", () => {
    const options = agentOptions(envelopeWith([], agents), "zcode", "YOLO");
    expect(options[0]).toEqual({ value: "YOLO", label: "YOLO" });
    expect(options).toHaveLength(3);
  });

  it("当前值是已存 subagent id（合法存量）时并入展示，不丢显示", () => {
    const options = agentOptions(envelopeWith([], agents), "zcode", "explore");
    expect(options[0]).toEqual({ value: "explore", label: "explore" });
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

describe("thoughtOptions 步骤 thought 下拉选项（Issue #207，与输入区同口径）", () => {
  const levels: MetadataThoughtLevelEntry[] = [
    { value: "low", name: "Fast responses with lighter reasoning", source: "test", default: true },
    { value: "high", name: "Greater reasoning depth for complex problems", source: "test" },
  ];

  it("value = 档位值（发布参数原值），label = 档位显示名", () => {
    const options = thoughtOptions(envelopeWith([], [], levels), "zcode", null);
    expect(options).toEqual([
      { value: "low", label: "Fast responses with lighter reasoning" },
      { value: "high", label: "Greater reasoning depth for complex problems" },
    ]);
  });

  it("当前值不在清单里时并入首个选项（模板可引用未采集的档位）", () => {
    const options = thoughtOptions(envelopeWith([], [], levels), "zcode", "ultra");
    expect(options[0]).toEqual({ value: "ultra", label: "ultra" });
    expect(options).toHaveLength(3);
  });

  it("metadata 缺失或档位清单为空时只返回并入的当前值", () => {
    expect(thoughtOptions(envelopeWith([], [], []), "zcode", "high")).toEqual([
      { value: "high", label: "high" },
    ]);
    expect(thoughtOptions(null, "zcode", null)).toEqual([]);
  });
});

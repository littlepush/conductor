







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

describe("modelOptions step level model under option", () => {
  it("uses model labels and hints for model options", () => {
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

  it("without duplicate name when", () => {
    const metadata = envelopeWith([modelEntry("glm-4.6", "GLM 4.6")]);
    const options = modelOptions(metadata, "zcode", null);
    expect(options).toEqual([{ value: "glm-4.6", label: "GLM 4.6" }]);
  });

  it("current when option (preserve original id)", () => {
    const metadata = envelopeWith([modelEntry("glm-4.6", "GLM 4.6")]);
    const options = modelOptions(metadata, "zcode", "account:legacy/old-model");
    expect(options[0]).toEqual({ value: "account:legacy/old-model", label: "account:legacy/old-model" });
    expect(options).toHaveLength(2);
  });

  it("metadata missing when only return current value", () => {
    expect(modelOptions(null, "zcode", "glm-4.6")).toEqual([{ value: "glm-4.6", label: "glm-4.6" }]);
    expect(modelOptions(null, "zcode", null)).toEqual([]);
  });
});

describe("providerOptions step provider under option (Issue #207, and input)", () => {
  it("keeps failed provider entries visible but disabled", () => {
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

  it("current when option", () => {
    const options = providerOptions(envelopeWith([], [], []), "ghost");
    expect(options[0]).toEqual({ value: "ghost", label: "ghost" });
  });
});

describe("agentOptions step agent under option (Issue #90 / #207)", () => {
  const agents: MetadataAgentEntry[] = [
    { id: "default", name: "Default", kind: "primary", description: "", source: "test" },
    { id: "yolo", name: "YOLO", kind: "primary", description: "", source: "test" },
    { id: "explore", name: "Explore", kind: "subagent", description: "", source: "test" },
  ];

  it("metadata id,label show (--agent only id)", () => {
    const options = agentOptions(envelopeWith([], agents), "zcode", null);
    expect(options).toEqual([
      { value: "default", label: "Default" },
      { value: "yolo", label: "YOLO" },
    ]);
  });

  it("subagent (baton 2 decline, and input)", () => {
    const options = agentOptions(envelopeWith([], agents), "zcode", null);
    expect(options.some((option) => option.value === "explore")).toBe(false);
  });

  it("current id list (show) when option", () => {
    const options = agentOptions(envelopeWith([], agents), "zcode", "YOLO");
    expect(options[0]).toEqual({ value: "YOLO", label: "YOLO" });
    expect(options).toHaveLength(3);
  });

  it("current subagent id() when show", () => {
    const options = agentOptions(envelopeWith([], agents), "zcode", "explore");
    expect(options[0]).toEqual({ value: "explore", label: "explore" });
    expect(options).toHaveLength(3);
  });

  it("current during id list when", () => {
    const options = agentOptions(envelopeWith([], agents), "zcode", "yolo");
    expect(options).toHaveLength(2);
  });

  it("metadata missing when only return current value", () => {
    expect(agentOptions(null, "zcode", "yolo")).toEqual([{ value: "yolo", label: "yolo" }]);
    expect(agentOptions(null, "zcode", null)).toEqual([]);
  });
});

describe("thoughtOptions step thought under option (Issue #207, and input)", () => {
  const levels: MetadataThoughtLevelEntry[] = [
    { value: "low", name: "Fast responses with lighter reasoning", source: "test", default: true },
    { value: "high", name: "Greater reasoning depth for complex problems", source: "test" },
  ];

  it("value = mode value (),label = mode show", () => {
    const options = thoughtOptions(envelopeWith([], [], levels), "zcode", null);
    expect(options).toEqual([
      { value: "low", label: "Fast responses with lighter reasoning" },
      { value: "high", label: "Greater reasoning depth for complex problems" },
    ]);
  });

  it("current when option (template)", () => {
    const options = thoughtOptions(envelopeWith([], [], levels), "zcode", "ultra");
    expect(options[0]).toEqual({ value: "ultra", label: "ultra" });
    expect(options).toHaveLength(3);
  });

  it("metadata missing or empty when only return current value", () => {
    expect(thoughtOptions(envelopeWith([], [], []), "zcode", "high")).toEqual([
      { value: "high", label: "high" },
    ]);
    expect(thoughtOptions(null, "zcode", null)).toEqual([]);
  });
});

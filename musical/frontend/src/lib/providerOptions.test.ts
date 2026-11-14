// 共享下拉选项装配测试（Issue #207：输入区与模板步骤检查器统一口径）：
// - provider：采集失败条目标记禁用；current 并入仅在传入时发生；
// - agent：候选只含 primary 条目（subagent 不进），value = id、label = 显示名；
// - thought：value = 档位值、label = 档位显示名（不再显示原始档位值）。

import { describe, expect, it } from "vitest";

import type {
  MetadataAgentEntry,
  MetadataProviderEntry,
  MetadataThoughtLevelEntry,
} from "./api/types";
import { buildPrimaryAgentOptions, buildProviderOptions, buildThoughtOptions } from "./providerOptions";

function providerEntry(patch: Partial<MetadataProviderEntry> = {}): MetadataProviderEntry {
  return {
    provider: "zcode",
    ok: true,
    agent: null,
    scope: { mode: "global", workdir: null },
    duration_ms: null,
    ...patch,
  };
}

function agentEntry(patch: Partial<MetadataAgentEntry> = {}): MetadataAgentEntry {
  return { id: "build", name: "Build", kind: "primary", description: "", source: "test", ...patch };
}

function thoughtEntry(value: string, name: string): MetadataThoughtLevelEntry {
  return { value, name, source: "test" };
}

describe("buildProviderOptions provider 下拉候选", () => {
  it("采集失败（ok=false）的条目标记为禁用", () => {
    const options = buildProviderOptions([
      providerEntry(),
      providerEntry({ provider: "codex", ok: false }),
    ]);
    expect(options).toEqual([
      { value: "zcode", label: "zcode", disabled: false },
      { value: "codex", label: "codex", disabled: true },
    ]);
  });

  it("不传 current 时不并入任何额外选项（输入区行为）", () => {
    const options = buildProviderOptions([providerEntry()]);
    expect(options).toHaveLength(1);
  });

  it("current 不在清单里时并入为首项（模板场景，不丢已存值显示）", () => {
    const options = buildProviderOptions([providerEntry()], "ghost");
    expect(options[0]).toEqual({ value: "ghost", label: "ghost" });
    expect(options).toHaveLength(2);
  });
});

describe("buildPrimaryAgentOptions agent 下拉候选", () => {
  it("只取 primary 条目：value = id、label = 显示名", () => {
    const options = buildPrimaryAgentOptions([
      agentEntry(),
      agentEntry({ id: "plan", name: "Plan" }),
    ]);
    expect(options).toEqual([
      { value: "build", label: "Build" },
      { value: "plan", label: "Plan" },
    ]);
  });

  it("subagent 条目不进候选（运行契约只认 primary id）", () => {
    const options = buildPrimaryAgentOptions([
      agentEntry(),
      agentEntry({ id: "explore", name: "Explore", kind: "subagent" }),
    ]);
    expect(options).toEqual([{ value: "build", label: "Build" }]);
  });

  it("空清单返回空数组（不合成任何占位项）", () => {
    expect(buildPrimaryAgentOptions([])).toEqual([]);
  });
});

describe("buildThoughtOptions thought 下拉候选", () => {
  it("value = 档位值、label = 档位显示名", () => {
    const options = buildThoughtOptions([
      thoughtEntry("low", "Fast responses with lighter reasoning"),
      thoughtEntry("high", "Greater reasoning depth for complex problems"),
    ]);
    expect(options).toEqual([
      { value: "low", label: "Fast responses with lighter reasoning" },
      { value: "high", label: "Greater reasoning depth for complex problems" },
    ]);
  });
});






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

describe("buildProviderOptions provider under", () => {
  it("failure (ok=false)", () => {
    const options = buildProviderOptions([
      providerEntry(),
      providerEntry({ provider: "codex", ok: false }),
    ]);
    expect(options).toEqual([
      { value: "zcode", label: "zcode", disabled: false },
      { value: "codex", label: "codex", disabled: true },
    ]);
  });

  it("omit current when option (input)", () => {
    const options = buildProviderOptions([providerEntry()]);
    expect(options).toHaveLength(1);
  });

  it("current when (template scenario, show)", () => {
    const options = buildProviderOptions([providerEntry()], "ghost");
    expect(options[0]).toEqual({ value: "ghost", label: "ghost" });
    expect(options).toHaveLength(2);
  });
});

describe("buildPrimaryAgentOptions agent under", () => {
  it("uses the provider ID as the value and display name as the label", () => {
    const options = buildPrimaryAgentOptions([
      agentEntry(),
      agentEntry({ id: "plan", name: "Plan" }),
    ]);
    expect(options).toEqual([
      { value: "build", label: "Build" },
      { value: "plan", label: "Plan" },
    ]);
  });

  it("subagent (only primary id)", () => {
    const options = buildPrimaryAgentOptions([
      agentEntry(),
      agentEntry({ id: "explore", name: "Explore", kind: "subagent" }),
    ]);
    expect(options).toEqual([{ value: "build", label: "Build" }]);
  });

  it("empty list return empty array ()", () => {
    expect(buildPrimaryAgentOptions([])).toEqual([]);
  });
});

describe("buildThoughtOptions thought under", () => {
  it("value = mode value,label = mode show", () => {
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

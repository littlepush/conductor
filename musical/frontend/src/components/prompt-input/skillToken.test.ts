




import { describe, expect, it } from "vitest";

import type { MetadataProviderEntry } from "../../lib/api/types";
import {
  buildSkillItems,
  filterSkillItems,
  groupSkillItems,
  moveSkillActive,
  scanSkillTokens,
} from "./skillToken";

const NAMES = new Set(["how-to-coding", "jargon-blocklist"]);

describe("scanSkillTokens", () => {
  it("with during tokenization, return name and", () => {
    const text = "/how-to-coding review first /jargon-blocklist discuss later";
    expect(scanSkillTokens(text, NAMES)).toEqual([
      { name: "how-to-coding", start: 0, end: "/how-to-coding".length },
      {
        name: "jargon-blocklist",
        start: "/how-to-coding review first ".length,
        end: "/how-to-coding review first /jargon-blocklist".length,
      },
    ]);
  });

  it("during: path, partially implemented, regular text", () => {
    expect(scanSkillTokens("/etc/hosts check", NAMES)).toEqual([]);
    expect(scanSkillTokens("/how-to please refactor", NAMES)).toEqual([]);
    expect(scanSkillTokens("/how-to-coding, and", NAMES)).toEqual([]);
    expect(scanSkillTokens("x /how-to-coding next", NAMES)).toEqual([
      { name: "how-to-coding", start: 2, end: 2 + "/how-to-coding".length },
    ]);
    expect(scanSkillTokens("", NAMES)).toEqual([]);
  });

  it("is case-sensitive and returns repeated tokens", () => {
    expect(scanSkillTokens("/How-To-Coding x", NAMES)).toEqual([]);
    const twice = scanSkillTokens("/how-to-coding and /how-to-coding", NAMES);
    expect(twice).toHaveLength(2);
  });
});

describe("buildSkillItems / filterSkillItems / groupSkillItems", () => {
  const providers: MetadataProviderEntry[] = [
    {
      provider: "zcode",
      ok: true,
      agent: { name: "ZCode", version: null },
      scope: { mode: "global", workdir: null },
      duration_ms: null,
      skills: [
        { id: "a", name: "how-to-coding", description: "coding standards", source: "user" },
        { id: "b", name: "make-design", description: "design standards", source: "user" },
        { id: "c", name: "inner-k8s", description: "cluster information", source: "plugin" },
      ],
    },
    {
      provider: "kimi",
      ok: true,
      agent: { name: "Kimi", version: null },
      scope: { mode: "global", workdir: null },
      duration_ms: null,
      skills: [{ id: "d", name: "kimi-skill", description: "Kimi-specific guidance", source: "user" }],
    },
    {
      provider: "codex",
      ok: false,
      agent: null,
      scope: { mode: "global", workdir: null },
      duration_ms: null,
      error: { code: "agent_start_failed", message: "exited" },
    },
  ];

  it("combines skills from all healthy providers and excludes failed providers", () => {
    const items = buildSkillItems(providers, null);
    expect(items.map((item) => item.name)).toEqual([
      "how-to-coding",
      "make-design",
      "inner-k8s",
      "kimi-skill",
    ]);
  });

  it("PROVIDER only provider", () => {
    const items = buildSkillItems(providers, "kimi");
    expect(items.map((item) => item.provider)).toEqual(["kimi"]);
  });

  it("filter:name and description contain case-insensitive", () => {
    const items = buildSkillItems(providers, null);
    expect(filterSkillItems(items, "CODING").map((item) => item.name)).toEqual(["how-to-coding"]);
    expect(filterSkillItems(items, "standards").map((item) => item.name)).toEqual([
      "how-to-coding",
      "make-design",
    ]);
    expect(filterSkillItems(items, "missing skill")).toEqual([]);
  });

  it("groups by source for one provider and by provider plus source for all providers", () => {
    const items = buildSkillItems(providers, null);
    const all = groupSkillItems(items, null);
    expect(all.map((group) => group.head)).toEqual([
      "zcode · user",
      "zcode · plugin",
      "kimi · user",
    ]);
    const onlyZcode = groupSkillItems(buildSkillItems(providers, "zcode"), "zcode");
    expect(onlyZcode.map((group) => group.head)).toEqual(["user", "plugin"]);
  });

  it("groups adjacent skills with the same source", () => {
    const groups = groupSkillItems(buildSkillItems(providers, "zcode"), "zcode");
    expect(groups[0].items).toHaveLength(2);
  });
});

describe("moveSkillActive", () => {
  it("wraps at both ends of the list", () => {
    expect(moveSkillActive(0, -1, 3)).toBe(2);
    expect(moveSkillActive(2, 1, 3)).toBe(0);
    expect(moveSkillActive(1, 1, 3)).toBe(2);
  });

  it("empty list and", () => {
    expect(moveSkillActive(0, 1, 0)).toBe(0);
    expect(moveSkillActive(0, -1, 1)).toBe(0);
  });
});

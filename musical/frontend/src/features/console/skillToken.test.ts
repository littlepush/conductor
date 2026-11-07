// 技能分词纯函数（skillToken.ts）：全量扫描 / 候选过滤与分组 / 键盘高亮移动。
// 行内节点渲染面（ComposerInput）与执行面（baton skill_token.py）共用这里
// 的分词定义——队列任务「编辑」回填原文后行内节点重现、baton 对同一文本
// 翻译出相同结果，靠的就是 scanSkillTokens 对任意含 /分词 文本的确定性。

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
  it("扫描所有命中分词，返回名字与字符区间", () => {
    const text = "/how-to-coding 先看 /jargon-blocklist 再说";
    expect(scanSkillTokens(text, NAMES)).toEqual([
      { name: "how-to-coding", start: 0, end: "/how-to-coding".length },
      {
        name: "jargon-blocklist",
        start: "/how-to-coding 先看 ".length,
        end: "/how-to-coding 先看 /jargon-blocklist".length,
      },
    ]);
  });

  it("不命中：路径、打了一半、紧邻标点、普通文本", () => {
    expect(scanSkillTokens("/etc/hosts 检查", NAMES)).toEqual([]);
    expect(scanSkillTokens("/how-to 请重构", NAMES)).toEqual([]);
    expect(scanSkillTokens("/how-to-coding, 以及", NAMES)).toEqual([]);
    expect(scanSkillTokens("先 /how-to-coding 再说", NAMES)).toEqual([
      { name: "how-to-coding", start: 2, end: 2 + "/how-to-coding".length },
    ]);
    expect(scanSkillTokens("", NAMES)).toEqual([]);
  });

  it("区分大小写；重复分词全部返回", () => {
    expect(scanSkillTokens("/How-To-Coding x", NAMES)).toEqual([]);
    const twice = scanSkillTokens("/how-to-coding 和 /how-to-coding", NAMES);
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
        { id: "a", name: "how-to-coding", description: "开发基础规范", source: "用户" },
        { id: "b", name: "make-design", description: "规范设计标准", source: "用户" },
        { id: "c", name: "inner-k8s", description: "内网集群信息", source: "插件" },
      ],
    },
    {
      provider: "kimi",
      ok: true,
      agent: { name: "Kimi", version: null },
      scope: { mode: "global", workdir: null },
      duration_ms: null,
      skills: [{ id: "d", name: "kimi-skill", description: "kimi 专属", source: "用户" }],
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

  it("PROVIDER 未选：全部 ok provider 的并集，failed 条目排除", () => {
    const items = buildSkillItems(providers, null);
    expect(items.map((item) => item.name)).toEqual([
      "how-to-coding",
      "make-design",
      "inner-k8s",
      "kimi-skill",
    ]);
  });

  it("PROVIDER 已选：只取该 provider 的技能", () => {
    const items = buildSkillItems(providers, "kimi");
    expect(items.map((item) => item.provider)).toEqual(["kimi"]);
  });

  it("过滤：name 与 description 包含匹配，大小写不敏感", () => {
    const items = buildSkillItems(providers, null);
    expect(filterSkillItems(items, "CODING").map((item) => item.name)).toEqual(["how-to-coding"]);
    expect(filterSkillItems(items, "规范").map((item) => item.name)).toEqual([
      "how-to-coding",
      "make-design",
    ]);
    expect(filterSkillItems(items, "不存在的技能")).toEqual([]);
  });

  it("分组：PROVIDER 已选组头为 source，未选为 provider · source", () => {
    const items = buildSkillItems(providers, null);
    const all = groupSkillItems(items, null);
    expect(all.map((group) => group.head)).toEqual([
      "zcode · 用户",
      "zcode · 插件",
      "kimi · 用户",
    ]);
    const onlyZcode = groupSkillItems(buildSkillItems(providers, "zcode"), "zcode");
    expect(onlyZcode.map((group) => group.head)).toEqual(["用户", "插件"]);
  });

  it("相邻同名 source 归入同组", () => {
    const groups = groupSkillItems(buildSkillItems(providers, "zcode"), "zcode");
    expect(groups[0].items).toHaveLength(2);
  });
});

describe("moveSkillActive", () => {
  it("首尾循环", () => {
    expect(moveSkillActive(0, -1, 3)).toBe(2);
    expect(moveSkillActive(2, 1, 3)).toBe(0);
    expect(moveSkillActive(1, 1, 3)).toBe(2);
  });

  it("空列表与单条目不越界", () => {
    expect(moveSkillActive(0, 1, 0)).toBe(0);
    expect(moveSkillActive(0, -1, 1)).toBe(0);
  });
});

// 技能分词纯函数（skillToken.ts）：解析 / 插入 / 移除 / 候选过滤与分组 /
// 键盘高亮移动。队列任务「编辑」回填原文（QueueSection.edit）后 chip 能否
// 重现，靠的就是 parseSkillToken 对任意含 /分词 文本的幂等解析——这里用
// 「插入 → 解析 → 移除 → 再解析」的往返用例锁住该性质。

import { describe, expect, it } from "vitest";

import type { MetadataProviderEntry } from "../../lib/api/types";
import {
  buildSkillItems,
  filterSkillItems,
  groupSkillItems,
  insertSkillToken,
  moveSkillActive,
  parseSkillToken,
  removeSkillToken,
} from "./skillToken";

const NAMES = new Set(["how-to-coding", "jargon-blocklist"]);

describe("parseSkillToken", () => {
  it("命中：返回名字与分词结束下标", () => {
    expect(parseSkillToken("/how-to-coding 请重构", NAMES)).toEqual({
      name: "how-to-coding",
      end: "/how-to-coding".length,
    });
  });

  it("只有分词本身也命中", () => {
    expect(parseSkillToken("/how-to-coding", NAMES)?.name).toBe("how-to-coding");
  });

  it("未命中：路径、前缀、普通文本都返回 null", () => {
    expect(parseSkillToken("/etc/hosts 检查", NAMES)).toBeNull();
    expect(parseSkillToken("/how-to 请重构", NAMES)).toBeNull();
    expect(parseSkillToken("先 /how-to-coding 再说", NAMES)).toBeNull();
    expect(parseSkillToken("", NAMES)).toBeNull();
  });

  it("区分大小写", () => {
    expect(parseSkillToken("/How-To-Coding x", NAMES)).toBeNull();
  });

  it("队列编辑回填形态（文本块按 \\n 拼接）幂等重现", () => {
    // QueueSection.edit 把排队项文本块原文拼回草稿；分词解析必须不依赖
    // 发送前的任何状态
    const text = ["/how-to-coding 请重构 podman", "补充：先出方案"].join("\n");
    expect(parseSkillToken(text, NAMES)?.name).toBe("how-to-coding");
  });
});

describe("insertSkillToken / removeSkillToken 往返", () => {
  it("选中：替换正在输入的过滤词为规范分词", () => {
    expect(insertSkillToken("/how", "how-to-coding")).toBe("/how-to-coding ");
    expect(insertSkillToken("", "how-to-coding")).toBe("/how-to-coding ");
  });

  it("移除：删掉分词与紧随空格，其余文本不动", () => {
    expect(removeSkillToken("/how-to-coding 请重构", "how-to-coding")).toBe("请重构");
    expect(removeSkillToken("/how-to-coding", "how-to-coding")).toBe("");
  });

  it("插入 → 解析 → 移除 → 再解析：无残留", () => {
    const inserted = insertSkillToken("/how", "how-to-coding");
    const parsed = parseSkillToken(inserted, NAMES);
    expect(parsed?.name).toBe("how-to-coding");
    const removed = removeSkillToken(inserted, "how-to-coding");
    expect(removed).toBe("");
    expect(parseSkillToken(removed, NAMES)).toBeNull();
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

  it("空列表与单条目不移动出界", () => {
    expect(moveSkillActive(0, 1, 0)).toBe(0);
    expect(moveSkillActive(0, -1, 1)).toBe(0);
  });
});

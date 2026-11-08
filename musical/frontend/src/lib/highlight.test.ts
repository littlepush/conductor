// 语法高亮纯函数测试：扩展名 → 语言映射（白名单内/外）、HTML 转义与 token 类
// 输出、高亮结果缓存（2026-11-09 Issue #86 性能项）。

import { describe, expect, it, vi } from "vitest";
import hljs from "highlight.js/lib/core";

import { highlightCode, languageForFile } from "./highlight";

describe("languageForFile", () => {
  it("白名单扩展名映射到注册语言", () => {
    expect(languageForFile("providers.ts")).toBe("typescript");
    expect(languageForFile("core.py")).toBe("python");
    expect(languageForFile("data.JSON".toLowerCase())).toBe("json");
    expect(languageForFile("README.md")).toBe("markdown");
    expect(languageForFile("run.sh")).toBe("bash");
    expect(languageForFile("ci.yaml")).toBe("yaml");
    expect(languageForFile("index.html")).toBe("xml");
    expect(languageForFile("app.css")).toBe("css");
    expect(languageForFile("pyproject.toml")).toBe("ini");
    expect(languageForFile("app.jsx")).toBe("javascript");
  });

  it("白名单外返回 null（纯文本渲染）", () => {
    expect(languageForFile("core.rs")).toBeNull();
    expect(languageForFile("main.go")).toBeNull();
    expect(languageForFile("Makefile")).toBeNull();
    expect(languageForFile(".gitignore")).toBeNull();
    expect(languageForFile("archive.tar.gz")).toBeNull();
  });
});

describe("highlightCode", () => {
  it("生成挂 token 类的 HTML（keyword/string 类可被皮肤变量映射）", () => {
    const html = highlightCode('import { x } from "mod"', "typescript");
    expect(html).toContain("hljs-keyword");
    expect(html).toContain("hljs-string");
  });

  it("language 为 null 时原样转义，不产生 token 类", () => {
    const html = highlightCode('<b>&"\n', null);
    expect(html).toBe("&lt;b&gt;&amp;&quot;\n");
    expect(html).not.toContain("hljs-");
  });

  it("未注册语言名按纯文本转义", () => {
    const html = highlightCode("fn main() { < > }", "rust");
    expect(html).not.toContain("hljs-keyword");
    expect(html).toContain("&lt;");
  });

  it("comment 类存在（映射 --text-dim 的锚点）", () => {
    const html = highlightCode("// hi\nlet a = 1", "javascript");
    expect(html).toContain("hljs-comment");
  });
});

describe("highlightCode 高亮缓存", () => {
  it("相同语言+代码只执行一次 highlight.js，之后命中缓存", () => {
    const spy = vi.spyOn(hljs, "highlight");
    try {
      const code = "const cacheProbe = 1;";
      const first = highlightCode(code, "javascript");
      const second = highlightCode(code, "javascript");
      expect(second).toBe(first);
      expect(spy).toHaveBeenCalledTimes(1);
      // 不同代码是新键，正常执行
      highlightCode(code + "\n// more", "javascript");
      expect(spy).toHaveBeenCalledTimes(2);
    } finally {
      spy.mockRestore();
    }
  });

  it("缓存容量有上限（200 条），超出淘汰最旧条目", () => {
    const spy = vi.spyOn(hljs, "highlight");
    try {
      // 灌入超过上限的不同代码，把最早的条目（含灌入批次的第一条）挤出去
      for (let i = 0; i < 260; i += 1) {
        highlightCode(`var evictionProbe${i} = ${i};`, "javascript");
      }
      const before = spy.mock.calls.length;
      // 灌入批次里最早的键已被淘汰：再次高亮会重新执行
      highlightCode("var evictionProbe0 = 0;", "javascript");
      expect(spy.mock.calls.length).toBe(before + 1);
    } finally {
      spy.mockRestore();
    }
  });
});

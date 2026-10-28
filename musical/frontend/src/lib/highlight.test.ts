// 语法高亮纯函数测试：扩展名 → 语言映射（白名单内/外）、HTML 转义与 token 类输出。

import { describe, expect, it } from "vitest";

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

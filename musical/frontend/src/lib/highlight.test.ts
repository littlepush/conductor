


import { describe, expect, it, vi } from "vitest";
import hljs from "highlight.js/lib/core";

import { highlightCode, languageForFile } from "./highlight";

describe("languageForFile", () => {
  it("maps allowlisted extensions to registered languages", () => {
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

  it("return null(plain text render)", () => {
    expect(languageForFile("core.rs")).toBeNull();
    expect(languageForFile("main.go")).toBeNull();
    expect(languageForFile("Makefile")).toBeNull();
    expect(languageForFile(".gitignore")).toBeNull();
    expect(languageForFile("archive.tar.gz")).toBeNull();
  });
});

describe("highlightCode", () => {
  it("token HTML(keyword/string variable)", () => {
    const html = highlightCode('import { x } from "mod"', "typescript");
    expect(html).toContain("hljs-keyword");
    expect(html).toContain("hljs-string");
  });

  it("language null when unchanged escape, token class", () => {
    const html = highlightCode('<b>&"\n', null);
    expect(html).toBe("&lt;b&gt;&amp;&quot;\n");
    expect(html).not.toContain("hljs-");
  });

  it("text escape", () => {
    const html = highlightCode("fn main() { < > }", "rust");
    expect(html).not.toContain("hljs-keyword");
    expect(html).toContain("&lt;");
  });

  it("comment class exists (--text-dim)", () => {
    const html = highlightCode("// hi\nlet a = 1", "javascript");
    expect(html).toContain("hljs-comment");
  });
});

describe("highlightCode cache", () => {
  it("runs highlight.js once for the same language and code, then uses the cache", () => {
    const spy = vi.spyOn(hljs, "highlight");
    try {
      const code = "const cacheProbe = 1;";
      const first = highlightCode(code, "javascript");
      const second = highlightCode(code, "javascript");
      expect(second).toBe(first);
      expect(spy).toHaveBeenCalledTimes(1);

      highlightCode(code + "\n// more", "javascript");
      expect(spy).toHaveBeenCalledTimes(2);
    } finally {
      spy.mockRestore();
    }
  });

  it("with limit (200 item), old", () => {
    const spy = vi.spyOn(hljs, "highlight");
    try {

      for (let i = 0; i < 260; i += 1) {
        highlightCode(`var evictionProbe${i} = ${i};`, "javascript");
      }
      const before = spy.mock.calls.length;

      highlightCode("var evictionProbe0 = 0;", "javascript");
      expect(spy.mock.calls.length).toBe(before + 1);
    } finally {
      spy.mockRestore();
    }
  });
});

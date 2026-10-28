// 语法高亮（方案 §4.2：highlight.js 用 core + 常用语言白名单注册，控制体积；
// 主题不引官方皮肤，token 类映射到皮肤变量，见 features/file-viewer/hljs-theme.css，
// keyword→--info、string→--ok、type→--warn、comment→--text-dim，天然三皮肤联动）。
//
// 语言白名单：js/ts/py/json/md/sh/yaml/xml/css/ini（方案 §4.6 风险表口径
//「js/ts/py/json/md/sh 等」）；不在白名单的扩展名返回 null，调用方按纯文本渲染。

import hljs from "highlight.js/lib/core";
import bash from "highlight.js/lib/languages/bash";
import css from "highlight.js/lib/languages/css";
import ini from "highlight.js/lib/languages/ini";
import javascript from "highlight.js/lib/languages/javascript";
import json from "highlight.js/lib/languages/json";
import markdown from "highlight.js/lib/languages/markdown";
import python from "highlight.js/lib/languages/python";
import typescript from "highlight.js/lib/languages/typescript";
import xml from "highlight.js/lib/languages/xml";
import yaml from "highlight.js/lib/languages/yaml";

hljs.registerLanguage("javascript", javascript);
hljs.registerLanguage("typescript", typescript);
hljs.registerLanguage("python", python);
hljs.registerLanguage("json", json);
hljs.registerLanguage("markdown", markdown);
hljs.registerLanguage("bash", bash);
hljs.registerLanguage("yaml", yaml);
hljs.registerLanguage("xml", xml);
hljs.registerLanguage("css", css);
hljs.registerLanguage("ini", ini);

/** 扩展名 → 注册语言名。 */
const EXT_TO_LANGUAGE: Record<string, string> = {
  js: "javascript",
  jsx: "javascript",
  mjs: "javascript",
  cjs: "javascript",
  ts: "typescript",
  tsx: "typescript",
  py: "python",
  json: "json",
  md: "markdown",
  markdown: "markdown",
  sh: "bash",
  bash: "bash",
  zsh: "bash",
  yml: "yaml",
  yaml: "yaml",
  html: "xml",
  htm: "xml",
  svg: "xml",
  xml: "xml",
  css: "css",
  toml: "ini",
  ini: "ini",
  cfg: "ini",
};

/** 文件名 → 注册语言名；不认识返回 null（纯文本渲染，不强行猜测）。 */
export function languageForFile(name: string): string | null {
  const dot = name.lastIndexOf(".");
  if (dot <= 0 || dot === name.length - 1) {
    return null;
  }
  return EXT_TO_LANGUAGE[name.slice(dot + 1).toLowerCase()] ?? null;
}

/** HTML 转义（不依赖 hljs 内部 API）。 */
function escapeHtml(text: string): string {
  return text
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

/**
 * 高亮一段代码返回 HTML（hljs 生成的 span 挂 token 类，颜色由
 * hljs-theme.css 映射皮肤变量）。language 为 null 或未注册时原样转义返回，
 * 调用方包 <pre><code> 即可。
 */
export function highlightCode(code: string, language: string | null): string {
  if (!language || !hljs.getLanguage(language)) {
    return escapeHtml(code);
  }
  try {
    return hljs.highlight(code, { language, ignoreIllegals: true }).value;
  } catch {
    return escapeHtml(code);
  }
}




//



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


export function languageForFile(name: string): string | null {
  const dot = name.lastIndexOf(".");
  if (dot <= 0 || dot === name.length - 1) {
    return null;
  }
  return EXT_TO_LANGUAGE[name.slice(dot + 1).toLowerCase()] ?? null;
}


function escapeHtml(text: string): string {
  return text
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}




const HIGHLIGHT_CACHE_LIMIT = 200;
const highlightCache = new Map<string, string>();







export function highlightCode(code: string, language: string | null): string {
  const key = `${language ?? ""}\u0000${code}`;
  const cached = highlightCache.get(key);
  if (cached !== undefined) {
    return cached;
  }
  let result: string;
  if (!language || !hljs.getLanguage(language)) {
    result = escapeHtml(code);
  } else {
    try {
      result = hljs.highlight(code, { language, ignoreIllegals: true }).value;
    } catch {
      result = escapeHtml(code);
    }
  }
  highlightCache.set(key, result);
  while (highlightCache.size > HIGHLIGHT_CACHE_LIMIT) {

    const oldest = highlightCache.keys().next().value;
    if (oldest === undefined) {
      break;
    }
    highlightCache.delete(oldest);
  }
  return result;
}

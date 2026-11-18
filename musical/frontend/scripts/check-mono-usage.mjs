// 防回归检查（Issue #166）：mono 字体只允许出现在白名单选择器/文件——
// mono 只留给数据值（输入框/下拉/列表编辑器里的值、chip 上的产物 key 与步骤 id、
// 画布连线标签与节点名、终端内容、数值读数）。界面文字一律 body。
import { readFileSync, readdirSync, statSync } from "node:fs";
import { join } from "node:path";

// 范围（#166）：features/settings/templates/——本批修复域。全站 mono 治理
// （components / console / mobile 的 200+ 处）另行立项，不在本检查范围。
const SRC = new URL("../src/features/settings/templates", import.meta.url).pathname;
// 白名单：文件级（终端内容/数据值组件）或「文件:选择器」级
const WHITELIST_FILES = new Set([
  "features/terminal-dock/TerminalDock.module.css",
  "features/settings/templates/ListEditor.module.css",
  "features/settings/templates/canvasNodes.module.css",
  "features/settings/templates/StepNode.module.css",
]);
// 数据值豁免白名单（选择器级）：mono 只留给数据值——
// 顶栏模板名（id 数据值）/ 缩放数值读数 / 连线标签 / 画布节点名与终态胶囊 / 列表编辑器值
const WHITELIST_RULES = new Set([
  "TemplateEditor.module.css:.titleName",
  "TemplateEditor.module.css:.zoomLabel",
  "TemplateEditor.module.css:.canvas",
  "ListEditor.module.css:.editor",
  "StepNode.module.css:.node",
  "canvasNodes.module.css:.terminal",
  "AdditionalInputsEditor.module.css:.order",
  "AdditionalInputsEditor.module.css:.sourceKey",
  "AdditionalInputsEditor.module.css:.preview",
]);

const violations = [];
function walk(dir) {
  for (const name of readdirSync(dir)) {
    const full = join(dir, name);
    if (statSync(full).isDirectory()) { walk(full); continue; }
    if (!name.endsWith(".module.css")) continue;
    const rel = full.slice(SRC.length + 1).replaceAll("\\", "/");
    if (WHITELIST_FILES.has(rel)) continue;
    const text = readFileSync(full, "utf8");
    // 逐选择器块检查：块内有 font-mono 且选择器不在白名单 → 违规
    const blocks = text.match(/[^{}]+\{[^{}]*\}/g) || [];
    for (const block of blocks) {
      const rawSelector = block.split("{")[0].trim();
      const selector = rawSelector.split("\n").pop().trim().split(",")[0];
      if (!/font-family:\s*var\(--font-mono\)/.test(block)) continue;
      const fileName = rel.split("/").pop();
      const key = `${fileName}:${selector.split(":")[0]}`;
      const whitelisted = [...WHITELIST_RULES].some((rule) => key.startsWith(rule));
      if (!whitelisted) violations.push(`${rel}: "${selector}" 使用 mono（界面文字应 body；mono 仅限数据值白名单）`);
    }
  }
}
walk(SRC);
if (violations.length) {
  console.error("mono 字体违规（Issue #166 防回归）：");
  for (const v of violations) console.error("  " + v);
  process.exit(1);
}
console.log("mono usage check passed");

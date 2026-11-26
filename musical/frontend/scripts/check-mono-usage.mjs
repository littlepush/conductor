// Regression check (Issue #166): mono fonts are allowed only in approved
// selectors or files. Reserve mono for data values, artifact keys, step IDs,
// canvas labels, node names, terminal content, and numeric readings. Use the
// body font for interface text.
import { readFileSync, readdirSync, statSync } from "node:fs";
import { join } from "node:path";

// Scope for #166: features/settings/templates. Other areas are checked by
// their own work items and are outside this script's scope.
const SRC = new URL("../src/features/settings/templates", import.meta.url).pathname;
// Allow entries by file or by file and selector.
const WHITELIST_FILES = new Set([
  "features/terminal-dock/TerminalDock.module.css",
  "features/settings/templates/ListEditor.module.css",
  "features/settings/templates/canvasNodes.module.css",
  "features/settings/templates/StepNode.module.css",
]);
// Selector exceptions contain data values such as template IDs, zoom values,
// edge labels, canvas node names, terminal-state chips, and list values.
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
    // Reject a selector block that uses font-mono without an exception.
    const blocks = text.match(/[^{}]+\{[^{}]*\}/g) || [];
    for (const block of blocks) {
      const rawSelector = block.split("{")[0].trim();
      const selector = rawSelector.split("\n").pop().trim().split(",")[0];
      if (!/font-family:\s*var\(--font-mono\)/.test(block)) continue;
      const fileName = rel.split("/").pop();
      const key = `${fileName}:${selector.split(":")[0]}`;
      const whitelisted = [...WHITELIST_RULES].some((rule) => key.startsWith(rule));
      if (!whitelisted) violations.push(`${rel}: "${selector}" uses mono for interface text; mono is limited to approved data values`);
    }
  }
}
walk(SRC);
if (violations.length) {
  console.error("Mono font violations (Issue #166 regression check):");
  for (const v of violations) console.error("  " + v);
  process.exit(1);
}
console.log("mono usage check passed");

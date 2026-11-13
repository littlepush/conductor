import { readFileSync } from "node:fs";
import { resolve } from "node:path";

// These files are covered now. Add other CSS modules as their design values are checked.
const checkedFiles = [
  "src/pages/settings/StatisticsPage.module.css",
  "src/features/settings/SettingsShell.module.css",
  "src/components/ScrollViewport.module.css",
];
const scrollContainers = checkedFiles.slice(0, 2);
const tokenSpacing = new Set(["6", "8", "10", "12", "14", "16", "20", "24", "32", "44"]);
const violations = [];

for (const file of checkedFiles) {
  const css = readFileSync(resolve(file), "utf8");
  const withoutComments = css.replace(/\/\*[\s\S]*?\*\//g, "");
  if (/#(?:[\da-f]{3,8})\b|\b(?:rgb|hsl)a?\s*\(/i.test(withoutComments)) {
    violations.push(`${file}: color must use a design variable`);
  }
  for (const match of withoutComments.matchAll(/\bfont-family\s*:\s*([^;]+);/g)) {
    if (!match[1].includes("var(--font")) violations.push(`${file}: font-family must use a design variable`);
  }
  for (const match of withoutComments.matchAll(/\bborder-radius\s*:\s*([^;]+);/g)) {
    const value = match[1].trim();
    if (!/^var\(--radius-[\w-]+\)$/.test(value) && value !== "50%" && !/^var\(--radius-row\) var\(--radius-row\) 0 0$/.test(value)) {
      violations.push(`${file}: border-radius must use a design variable (${value})`);
    }
  }
  for (const match of withoutComments.matchAll(/\b(?:gap|margin(?:-[a-z]+)?|padding(?:-[a-z]+)?)\s*:\s*([^;]+);/g)) {
    for (const px of match[1].matchAll(/(?<![\w-])(\d+(?:\.\d+)?)px\b/g)) {
      if (tokenSpacing.has(px[1])) violations.push(`${file}: common spacing ${px[1]}px must use a design variable`);
    }
  }
  if (scrollContainers.includes(file) && /\boverflow(?:-[xy])?\s*:\s*(?:auto|scroll)\s*;/.test(withoutComments)) {
    violations.push(`${file}: use ScrollViewport for scrolling`);
  }
}

const shell = readFileSync(resolve("src/features/settings/SettingsShell.tsx"), "utf8");
const viewport = readFileSync(resolve("src/components/ScrollViewport.tsx"), "utf8");
if (!shell.includes("<ScrollViewport>")) violations.push("SettingsShell must use ScrollViewport");
if (!viewport.includes("overlay-scroll")) violations.push("ScrollViewport must hide its native scrollbar");

if (violations.length) {
  process.stderr.write(`${violations.join("\n")}\n`);
  process.exitCode = 1;
} else {
  process.stdout.write("Design CSS checks passed\n");
}

import { readFileSync, readdirSync } from "node:fs";
import { join, resolve } from "node:path";

// These files are covered now. Add other CSS modules as their design values are checked.
const checkedFiles = [
  "src/pages/settings/StatisticsPage.module.css",
  "src/features/settings/SettingsShell.module.css",
  "src/components/ScrollViewport.module.css",
];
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
}

// Scroll rule (design-spec.md section 3, "Scrollbars", Issue #222): every CSS module that
// declares `overflow: auto|scroll` must be registered in scrollExceptionReasons
// with a reason, otherwise the container shows a native scrollbar somewhere.
// A registration is NOT an approval to keep native scrollbars on desktop: the
// shared ScrollViewport / HorizontalScroll components own the overflow rules,
// and every other entry hides its native scrollbar via `.overlay-scroll` in
// the paired TSX (textarea exception per design-spec section 3).
const scrollExceptionReasons = {
  "src/components/ScrollViewport.module.css": "the shared scroll viewport itself (applies overlay-scroll in its TSX)",
  "src/components/HorizontalScroll.module.css": "the shared horizontal scroll component itself (applies overlay-scroll in its TSX)",
  "src/components/prompt-input/promptInput.module.css": "composer textarea per the design-spec section 3 exception; skill menu pairs overlay-scroll in SkillMenu.tsx",
  "src/components/Select.module.css": "panel pairs overlay-scroll in Select.tsx",
  "src/features/console/timeline/Timeline.module.css": "timeline pairs overlay-scroll in Timeline.tsx",
  "src/features/console/timeline/InputDetailDrawer.module.css": "drawer body pairs overlay-scroll in InputDetailDrawer.tsx",
  "src/pages/SessionConsolePage.module.css": "timeline pairs overlay-scroll in SessionConsolePage.tsx",
  "src/features/console/Sidebar.module.css": "session list pairs overlay-scroll in Sidebar.tsx",
  "src/features/console/Inspector.module.css": "content pairs overlay-scroll in Inspector.tsx",
  "src/features/settings/templates/PanelShell.module.css": "panel body pairs overlay-scroll in PanelShell.tsx",
  "src/features/open-session/OpenSessionModal.module.css": "completion list pairs overlay-scroll in OpenSessionModal.tsx",
  "src/features/terminal-dock/TerminalDock.module.css": "tab strip hides its own scrollbar (scrollbar-width none); narrow-screen tab row, no thumb by design",
  "src/mobile/console/MobileConsolePage.module.css": "mobile pattern: overlay-scroll in TSX, touch scrolling (design-spec section 3 mobile note)",
  "src/mobile/settings/MobileSettings.module.css": "mobile pattern: overlay-scroll in TSX, touch scrolling (design-spec section 3 mobile note)",
  "src/mobile/home/MobileHomePage.module.css": "mobile pattern: overlay-scroll in TSX, touch scrolling (design-spec section 3 mobile note)",
  "src/mobile/sessions/OpenSessionSheet.module.css": "mobile pattern: overlay-scroll in TSX, touch scrolling (design-spec section 3 mobile note)",
  "src/mobile/templates/MobileTemplateCanvasPage.module.css": "mobile pattern: overlay-scroll in TSX, touch scrolling (design-spec section 3 mobile note)",
  "src/dev/ControlsPage.module.css": "dev-only controls preview scrolls inside itself (document locked, Issue #240); page pairs overlay-scroll in ControlsPage.tsx",
};

function listCssModules(dir) {
  const entries = [];
  for (const name of readdirSync(dir, { withFileTypes: true })) {
    if (name.isDirectory()) {
      entries.push(...listCssModules(join(dir, name.name)));
    } else if (name.name.endsWith(".module.css")) {
      entries.push(join(dir, name.name));
    }
  }
  return entries;
}

for (const absolute of listCssModules("src")) {
  const file = absolute.split(/[\\/]/).join("/");
  const css = readFileSync(resolve(absolute), "utf8");
  const withoutComments = css.replace(/\/\*[\s\S]*?\*\//g, "");
  if (/\boverflow(?:-[xy])?\s*:\s*(?:auto|scroll)\s*;/.test(withoutComments) && !scrollExceptionReasons[file]) {
    violations.push(
      `${file}: bare overflow auto/scroll is not allowed (design-spec section 3) — hide the native scrollbar with overlay-scroll or wrap in ScrollViewport/HorizontalScroll; if the container must keep it, register the file in scrollExceptionReasons with a reason`,
    );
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

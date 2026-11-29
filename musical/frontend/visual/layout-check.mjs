// S2 layout dimension assertions from the U5 and U7 verification tables.
//
// npm run visual:layout
//
// Four layout states from design-spec section 2:
//   A default, 1440×900: sidebar 264, inspector 296, content column 800
//   B collapsed sidebar: sidebar 52, content column remains 800
//   C both panels collapsed: inspector strip 48, content column remains 800
//   D ultrawide, 2100×900: panels unchanged and the 800 column is centered
// U7 also checks a full-height 720 px file drawer and a full-width 294 px
// terminal dock. The approved image measures 294.5 px even though an older
// design-spec entry says 280; the PNG scan and rationale are recorded in
// visual/calibration/README.md#layout-assertion-measurements. This local
// fixture check is not part of CI.

import { createServer } from "vite";
import { chromium } from "playwright";
import path from "node:path";
import { fileURLToPath } from "node:url";

const FRONTEND_DIR = path.dirname(path.dirname(fileURLToPath(import.meta.url)));

const results = [];
function check(name, actual, expected, tol = 1) {
  const pass = Math.abs(actual - expected) <= tol;
  results.push({ name, actual, expected, pass });
  return pass;
}

async function main() {
  const server = await createServer({
    root: FRONTEND_DIR,
    server: { port: 5199, strictPort: true, host: "127.0.0.1" },
    logLevel: "warn",
  });
  await server.listen();

  const browser = await chromium.launch();
  try {
    // ---------- A/B/C: 1440×900 ----------
    const page = await (await browser.newContext({ viewport: { width: 1440, height: 900 }, deviceScaleFactor: 2 })).newPage();
    await page.goto("http://127.0.0.1:5199/?fixture=s2-4#/", { waitUntil: "networkidle" });
    await page.evaluate(async () => {
      await document.fonts.ready;
      await new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)));
    });

    const sidebarWidth = () => page.locator('[data-layout="sidebar"]').evaluate((el) => el.getBoundingClientRect().width);
    const inspectorWidth = () =>
      page.locator('[data-layout="inspector"]').evaluate((el) => el.getBoundingClientRect().width).catch(() => 0);
    const stripWidth = () =>
      page.locator('[data-layout="inspector-strip"]').evaluate((el) => el.getBoundingClientRect().width).catch(() => 0);
    const contentCol = () => page.locator('[data-layout="content-col"]').evaluate((el) => el.getBoundingClientRect().width);

    // A: default.
    check("A sidebar 264", await sidebarWidth(), 264);
    check("A inspector 296", await inspectorWidth(), 296);
    check("A content column 800", await contentCol(), 800);

    // B: sidebar collapsed.
    await page.getByRole("button", { name: "Collapse sidebar" }).click();
    check("B sidebar 52", await sidebarWidth(), 52);
    check("B inspector remains 296", await inspectorWidth(), 296);
    check("B content column remains 800", await contentCol(), 800);

    // C: both panels collapsed.
    await page.getByRole("button", { name: "Collapse panel" }).click();
    check("C sidebar 52", await sidebarWidth(), 52);
    check("C inspector strip 48", await stripWidth(), 48);
    check("C content column remains 800", await contentCol(), 800);

    // Restore both panels and verify that their expand buttons work.
    await page.getByRole("button", { name: "Expand panel" }).click();
    await page.getByRole("button", { name: "Expand sidebar" }).click();
    check("restored sidebar 264", await sidebarWidth(), 264);
    check("restored inspector 296", await inspectorWidth(), 296);
    await page.close();

    // ---------- D: 21:9 ultrawide (2100×900) ----------
    const wide = await (await browser.newContext({ viewport: { width: 2100, height: 900 }, deviceScaleFactor: 2 })).newPage();
    await wide.goto("http://127.0.0.1:5199/?fixture=s2-4#/", { waitUntil: "networkidle" });
    await wide.evaluate(async () => {
      await document.fonts.ready;
      await new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)));
    });
    check("D sidebar remains 264", await wide.locator('[data-layout="sidebar"]').evaluate((el) => el.getBoundingClientRect().width), 264);
    check("D inspector 296", await wide.locator('[data-layout="inspector"]').evaluate((el) => el.getBoundingClientRect().width), 296);
    const geo = await wide.locator('[data-layout="content-col"]').evaluate((el) => {
      const r = el.getBoundingClientRect();
      const p = el.parentElement.getBoundingClientRect();
      return { width: r.width, relLeft: r.left - p.left, parentWidth: p.width };
    });
    check("D content column 800", geo.width, 800);
    // Center within the parent with a tolerance of 2 px.
    check("D content column centered", geo.relLeft, (geo.parentWidth - 800) / 2, 2);
    const topbarWidth = await wide.locator("header").first().evaluate((el) => el.getBoundingClientRect().width);
    check("D top bar spans 2100", topbarWidth, 2100);
    await wide.close();

    // ---------- U7: file drawer 720 / terminal dock 294 ----------
    const u7 = await (await browser.newContext({ viewport: { width: 1440, height: 900 }, deviceScaleFactor: 2 })).newPage();
    await u7.goto("http://127.0.0.1:5199/?fixture=s2-6#/session/cs_dev_pipeline?server=srv_local", { waitUntil: "networkidle" });
    await u7.evaluate(async () => {
      await document.fonts.ready;
      await new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)));
    });
    // The 720 px drawer covers the full viewport, including the top bar.
    const drawerGeo = await u7.locator('[role="dialog"]').evaluate((el) => {
      const r = el.getBoundingClientRect();
      return { width: r.width, top: r.top, height: r.height };
    });
    check("drawer width 720", drawerGeo.width, 720);
    check("drawer starts at top 0", drawerGeo.top, 0);
    check("drawer height 900", drawerGeo.height, 900);
    // The approved PNG measures the Explorer tree at 220 px.
    const treeWidth = await u7.locator('[data-layout="file-tree"]').evaluate((el) => el.getBoundingClientRect().width);
    check("Explorer tree 220", treeWidth, 220);
    await u7.close();

    const u7t = await (await browser.newContext({ viewport: { width: 1440, height: 900 }, deviceScaleFactor: 2 })).newPage();
    await u7t.goto("http://127.0.0.1:5199/?fixture=s2-7#/session/cs_dev_pipeline?server=srv_local", { waitUntil: "networkidle" });
    await u7t.evaluate(async () => {
      await document.fonts.ready;
      await new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)));
    });
    const dockGeo = await u7t.locator('[data-layout="terminal-dock"]').evaluate((el) => {
      const r = el.getBoundingClientRect();
      return { width: r.width, height: r.height, bottom: r.bottom };
    });
    check("terminal dock spans 1440", dockGeo.width, 1440);
    check("terminal dock height 294", dockGeo.height, 294);
    check("terminal dock bottom 900", dockGeo.bottom, 900);
    await u7t.close();

    // ---------- Appearance cards remain equal at the narrow test width ----------
    const narrow = await (await browser.newContext({ viewport: { width: 860, height: 688 }, deviceScaleFactor: 2 })).newPage();
    await narrow.goto("http://127.0.0.1:5199/#/settings/appearance", { waitUntil: "networkidle" });
    await narrow.evaluate(async () => {
      await document.fonts.ready;
    });
    const cardWidths = await narrow.evaluate(() =>
      [...document.querySelector("[class*=cards]").children].map((c) => c.getBoundingClientRect().width),
    );
    for (const [index, w] of cardWidths.entries()) {
      check(`appearance card ${index + 1} equal width at 860`, w, cardWidths[0], 1);
    }
    await narrow.close();
  } finally {
    await browser.close();
    await server.close();
  }

  let failed = 0;
  for (const r of results) {
    console.log(`${r.pass ? "PASS" : "FAIL"}  ${r.name}  actual ${r.actual}  expected ${r.expected}`);
    if (!r.pass) failed += 1;
  }
  console.log(`\nLayout assertions: ${results.length - failed}/${results.length} passed`);
  process.exit(failed > 0 ? 1 : 0);
}

main();

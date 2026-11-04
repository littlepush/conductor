// S2 布局尺寸断言（方案 U5 / U7 验证表：playwright 尺寸断言）。
//
// npm run visual:layout
//
// 四布局状态（design-spec §二）逐项断言：
//   A 默认        视口 1440×900：侧栏 264、右面板 296、内容列 800
//   B 侧栏收起    侧栏 52、内容列仍为 800
//   C 双栏收起    右栏收成 48 宽窄轨、内容列仍为 800
//   D 超宽屏      视口 2100×900：侧栏 264 / 面板 296 不变、内容列 800 且水平居中
// U7 尺寸（方案 U7 验证表）：
//   文件抽屉 720 宽全高（fixture=s2-6 抽屉态断言）
//   终端面板 294 高全宽（fixture=s2-7；design-spec 写 280，定稿图实测 294.5，
//   按 PNG 像素扫描口径取 294，依据留档 visual/calibration/u7/README §二）
// 跑 dev server（fixture 固定数据态），本机执行，不进 CI。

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
    // ---------- A/B/C：1440×900 ----------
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

    // A 默认
    check("A 侧栏 264", await sidebarWidth(), 264);
    check("A 右面板 296", await inspectorWidth(), 296);
    check("A 内容列 800", await contentCol(), 800);

    // B 侧栏收起
    await page.getByRole("button", { name: "Collapse sidebar" }).click();
    check("B 侧栏 52", await sidebarWidth(), 52);
    check("B 右面板 296（不变）", await inspectorWidth(), 296);
    check("B 内容列 800（不变）", await contentCol(), 800);

    // C 双栏收起
    await page.getByRole("button", { name: "Collapse panel" }).click();
    check("C 侧栏 52", await sidebarWidth(), 52);
    check("C 右栏窄轨 48", await stripWidth(), 48);
    check("C 内容列 800（不变）", await contentCol(), 800);

    // 展开复原（同时验证展开按钮可用）
    await page.getByRole("button", { name: "Expand panel" }).click();
    await page.getByRole("button", { name: "Expand sidebar" }).click();
    check("复原 侧栏 264", await sidebarWidth(), 264);
    check("复原 右面板 296", await inspectorWidth(), 296);
    await page.close();

    // ---------- D：21:9 超宽（2100×900） ----------
    const wide = await (await browser.newContext({ viewport: { width: 2100, height: 900 }, deviceScaleFactor: 2 })).newPage();
    await wide.goto("http://127.0.0.1:5199/?fixture=s2-4#/", { waitUntil: "networkidle" });
    await wide.evaluate(async () => {
      await document.fonts.ready;
      await new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)));
    });
    check("D 侧栏 264（chrome 全宽不变）", await wide.locator('[data-layout="sidebar"]').evaluate((el) => el.getBoundingClientRect().width), 264);
    check("D 右面板 296", await wide.locator('[data-layout="inspector"]').evaluate((el) => el.getBoundingClientRect().width), 296);
    const geo = await wide.locator('[data-layout="content-col"]').evaluate((el) => {
      const r = el.getBoundingClientRect();
      const p = el.parentElement.getBoundingClientRect();
      return { width: r.width, relLeft: r.left - p.left, parentWidth: p.width };
    });
    check("D 内容列 800", geo.width, 800);
    // 居中：内容列相对父容器左缘 = (父宽 - 800) / 2（±2px）
    check("D 内容列居中", geo.relLeft, (geo.parentWidth - 800) / 2, 2);
    const topbarWidth = await wide.locator("header").first().evaluate((el) => el.getBoundingClientRect().width);
    check("D 顶栏全宽 2100", topbarWidth, 2100);
    await wide.close();

    // ---------- U7：文件抽屉 720 / 终端面板 294 ----------
    const u7 = await (await browser.newContext({ viewport: { width: 1440, height: 900 }, deviceScaleFactor: 2 })).newPage();
    await u7.goto("http://127.0.0.1:5199/?fixture=s2-6#/session/cs_dev_pipeline?server=srv_local", { waitUntil: "networkidle" });
    await u7.evaluate(async () => {
      await document.fonts.ready;
      await new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)));
    });
    // 抽屉 720 宽、全高（覆盖到视口顶，顶栏之上）
    const drawerGeo = await u7.locator('[role="dialog"]').evaluate((el) => {
      const r = el.getBoundingClientRect();
      return { width: r.width, top: r.top, height: r.height };
    });
    check("抽屉宽 720", drawerGeo.width, 720);
    check("抽屉全高（顶 0）", drawerGeo.top, 0);
    check("抽屉高 900", drawerGeo.height, 900);
    // Explorer 树 220 宽（定稿图 PNG 实测口径）
    const treeWidth = await u7.locator('[data-layout="file-tree"]').evaluate((el) => el.getBoundingClientRect().width);
    check("Explorer 树 220", treeWidth, 220);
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
    check("终端面板全宽 1440", dockGeo.width, 1440);
    check("终端面板高 294", dockGeo.height, 294);
    check("终端面板贴底（bottom 900）", dockGeo.bottom, 900);
    await u7t.close();

    // ---------- 外观页皮肤卡严格等分（窄窗口也不被徽章最小宽撑破，2026-11-04） ----------
    const narrow = await (await browser.newContext({ viewport: { width: 860, height: 688 }, deviceScaleFactor: 2 })).newPage();
    await narrow.goto("http://127.0.0.1:5199/#/settings/appearance", { waitUntil: "networkidle" });
    await narrow.evaluate(async () => {
      await document.fonts.ready;
    });
    const cardWidths = await narrow.evaluate(() =>
      [...document.querySelector("[class*=cards]").children].map((c) => c.getBoundingClientRect().width),
    );
    for (const [index, w] of cardWidths.entries()) {
      check(`外观皮肤卡等分 @860 卡${index + 1}`, w, cardWidths[0], 1);
    }
    await narrow.close();
  } finally {
    await browser.close();
    await server.close();
  }

  let failed = 0;
  for (const r of results) {
    console.log(`${r.pass ? "PASS" : "FAIL"}  ${r.name}  实际 ${r.actual}  期望 ${r.expected}`);
    if (!r.pass) failed += 1;
  }
  console.log(`\n布局尺寸断言：${results.length - failed}/${results.length} 通过`);
  process.exit(failed > 0 ? 1 : 0);
}

main();

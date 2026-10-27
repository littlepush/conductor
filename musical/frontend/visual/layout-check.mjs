// S2 布局尺寸断言（方案 U5 验证表第 1 条：playwright 尺寸断言）。
//
// npm run visual:layout
//
// 四布局状态（design-spec §二）逐项断言：
//   A 默认        视口 1440×900：侧栏 264、右面板 296、内容列 800
//   B 侧栏收起    侧栏 52、内容列仍为 800
//   C 双栏收起    右栏收成 12 宽边条、内容列仍为 800
//   D 超宽屏      视口 2100×900：侧栏 264 / 面板 296 不变、内容列 800 且水平居中
// 终端位 280 与文件抽屉 720 是 U7 尺寸，本期不做（方案 U5 验证表）。
// 跑 dev server（fixture=s2-4 固定数据态），本机执行，不进 CI。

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
    server: { port: 5199, strictPort: true },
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
    check("C 右栏边条 12", await stripWidth(), 12);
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

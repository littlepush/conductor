// 像素对比驱动脚本（方案 §4.7-4）。
//
// npm run visual       对设计稿定稿图对比（designs/web/ 的 PNG，terminal 皮肤）
// npm run visual:self  对自身历史基线回归（三皮肤基线，visual/baselines/<skin>/）
//   --update           更新 visual:self 基线（只允许在本里程碑定稿时执行）
//   --milestone <名>   报告输出目录名，默认 u1
//
// 流程：程序化启动 vite dev server → playwright 按清单截图
// （页面 1440×900 deviceScaleFactor=2；组件按容器 = PNG 物理像素 ÷ 2）
// → pixelmatch 逐像素比对（threshold=0.1）→ 报告（比例 + diff 叠层图）
// 输出到 <仓库>/.opencode/tmp/visual/<milestone>/，不进版本库。
// 只在开发机本地执行，不进 CI（CI 字体渲染差异不可控）。

import { mkdirSync, readFileSync, writeFileSync, existsSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

import { chromium } from "playwright";
import pixelmatch from "pixelmatch";
import pngpkg from "pngjs";
import { createServer } from "vite";

import { PAGE_VIEWPORT, SELF_SKINS, TARGETS } from "./manifest.mjs";

const { PNG } = pngpkg;

const FRONTEND_DIR = path.dirname(path.dirname(fileURLToPath(import.meta.url)));
const REPO_ROOT = path.resolve(FRONTEND_DIR, "../..");

// 判定阈值（U1 定标后冻结，见 musical/README.md「视觉对比」一节）
const PIXELMATCH_THRESHOLD = 0.1;
const MAX_DIFF_RATIO = 0.01;
// 组件基准图是透明背景导出，对比前铺 terminal 皮肤的 bg-base 压平
const FLATTEN_BG = { r: 0x0a, g: 0x0e, b: 0x0a };

function parseArgs() {
  const args = process.argv.slice(2);
  const mode = args.includes("--mode=self") ? "self" : "designs";
  const milestoneIdx = args.findIndex((a) => a === "--milestone" || a.startsWith("--milestone="));
  const milestone =
    milestoneIdx >= 0
      ? args[milestoneIdx].includes("=")
        ? args[milestoneIdx].split("=")[1]
        : args[milestoneIdx + 1]
      : "u1";
  return {
    mode,
    update: args.includes("--update"),
    milestone: milestone || "u1",
  };
}

/** 等字体加载完 + 两帧渲染，消除时序性差异。 */
async function waitStable(page) {
  await page.evaluate(async () => {
    await document.fonts.ready;
    await new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve)));
  });
  await page.waitForTimeout(100);
}

function flattenOnto(png, rgb) {
  for (let i = 0; i < png.data.length; i += 4) {
    const a = png.data[i + 3] / 255;
    png.data[i] = Math.round(png.data[i] * a + rgb.r * (1 - a));
    png.data[i + 1] = Math.round(png.data[i + 1] * a + rgb.g * (1 - a));
    png.data[i + 2] = Math.round(png.data[i + 2] * a + rgb.b * (1 - a));
    png.data[i + 3] = 255;
  }
  return png;
}

function comparePngs(actualPath, expectedPath, diffPath, { flatten = false } = {}) {
  const actual = PNG.sync.read(readFileSync(actualPath));
  let expected = PNG.sync.read(readFileSync(expectedPath));
  if (flatten) expected = flattenOnto(expected, FLATTEN_BG);
  if (actual.width !== expected.width || actual.height !== expected.height) {
    return {
      error: `尺寸不一致：实际 ${actual.width}×${actual.height}，基准 ${expected.width}×${expected.height}`,
      ratio: 1,
    };
  }
  const diff = new PNG({ width: actual.width, height: actual.height });
  const count = pixelmatch(actual.data, expected.data, diff.data, actual.width, actual.height, {
    threshold: PIXELMATCH_THRESHOLD,
  });
  mkdirSync(path.dirname(diffPath), { recursive: true });
  writeFileSync(diffPath, PNG.sync.write(diff));
  return { ratio: count / (actual.width * actual.height), diffCount: count };
}

async function shootTarget(browser, serverOrigin, target, reportDir, skin) {
  const benchmarkPath = path.join(REPO_ROOT, target.benchmark);
  const benchmarkPng = PNG.sync.read(readFileSync(benchmarkPath));

  const context = await browser.newContext({
    viewport:
      target.kind === "page"
        ? PAGE_VIEWPORT
        : {
            width: Math.ceil(benchmarkPng.width / 2),
            height: Math.ceil(benchmarkPng.height / 2),
          },
    deviceScaleFactor: 2,
  });
  if (skin) {
    await context.addInitScript((s) => {
      localStorage.setItem("conductor.skin", s);
      localStorage.setItem("conductor.density", "standard");
    }, skin);
  }
  const page = await context.newPage();

  const fixtureParam = target.fixture ? `?fixture=${target.fixture}` : "";
  await page.goto(`${serverOrigin}/${fixtureParam}#${target.hash}`, { waitUntil: "networkidle" });
  await waitStable(page);

  const shotPath = path.join(reportDir, `${target.name}${skin ? `.${skin}` : ""}.actual.png`);
  if (target.kind === "page") {
    await page.screenshot({ path: shotPath });
  } else {
    // 组件容器尺寸 = 基准图 PNG 物理像素 ÷ 2（方案 §4.7-4，components.md 有 ±1px 取整差异）。
    // 容器按 PNG÷2 的 CSS 尺寸布局，dsf=2 整视口截图后按物理像素精确裁剪：
    // 内容从页面原点排布，多出的整行在底部裁掉，输出尺寸与基准 PNG 严格一致。
    await page.evaluate(({ w, h }) => {
      const el = document.querySelector("[data-visual]");
      if (el) {
        el.style.width = `${w}px`;
        el.style.height = `${h}px`;
      }
    }, { w: benchmarkPng.width / 2, h: benchmarkPng.height / 2 });
    await page.waitForTimeout(50);
    const rawPath = shotPath.replace(/\.png$/, ".raw.png");
    await page.screenshot({ path: rawPath });
    const raw = PNG.sync.read(readFileSync(rawPath));
    const cropped = new PNG({ width: benchmarkPng.width, height: benchmarkPng.height });
    PNG.bitblt(raw, cropped, 0, 0, benchmarkPng.width, benchmarkPng.height, 0, 0);
    writeFileSync(shotPath, PNG.sync.write(cropped));
  }
  await context.close();
  return { benchmarkPath, shotPath };
}

async function main() {
  const { mode, update, milestone } = parseArgs();
  const reportDir = path.join(REPO_ROOT, ".opencode", "tmp", "visual", milestone);
  mkdirSync(reportDir, { recursive: true });
  const baselineDir = path.join(FRONTEND_DIR, "visual", "baselines");

  const server = await createServer({
    root: FRONTEND_DIR,
    server: { port: 5199, strictPort: true },
    logLevel: "warn",
  });
  await server.listen();
  const serverOrigin = "http://127.0.0.1:5199";

  const browser = await chromium.launch();
  const results = [];

  try {
    for (const target of TARGETS) {
      if (mode === "designs") {
        const { benchmarkPath, shotPath } = await shootTarget(browser, serverOrigin, target, reportDir, null);
        const result = comparePngs(shotPath, benchmarkPath, path.join(reportDir, `${target.name}.diff.png`), {
          flatten: target.kind === "component",
        });
        results.push({ name: target.name, budget: target.budget, ...result });
      } else {
        for (const skin of SELF_SKINS) {
          const { shotPath } = await shootTarget(browser, serverOrigin, target, reportDir, skin);
          const baselinePath = path.join(baselineDir, skin, `${target.name}.png`);
          if (update || !existsSync(baselinePath)) {
            mkdirSync(path.dirname(baselinePath), { recursive: true });
            writeFileSync(baselinePath, readFileSync(shotPath));
            results.push({ name: `${target.name} [${skin}]`, updated: true });
          } else {
            const result = comparePngs(shotPath, baselinePath, path.join(reportDir, `${target.name}.${skin}.diff.png`));
            results.push({ name: `${target.name} [${skin}]`, budget: target.budget, ...result });
          }
        }
      }
    }
  } finally {
    await browser.close();
    await server.close();
  }

  // 摘要落盘 + 打印
  const summary = results.map((r) => {
    if (r.updated) return { name: r.name, status: "baseline-updated" };
    if (r.error) return { name: r.name, status: "error", error: r.error, ratio: r.ratio };
    const budget = r.budget ?? MAX_DIFF_RATIO;
    const pass = r.ratio <= budget;
    return {
      name: r.name,
      status: pass ? "pass" : "fail",
      ratio: Number(r.ratio.toFixed(5)),
      diffCount: r.diffCount,
      budget,
    };
  });
  writeFileSync(path.join(reportDir, "summary.json"), JSON.stringify(summary, null, 2));

  console.log(`\n像素对比报告（mode=${mode}，threshold=${PIXELMATCH_THRESHOLD}）`);
  console.log(`报告目录：${reportDir}\n`);
  let failed = 0;
  for (const row of summary) {
    if (row.status === "baseline-updated") console.log(`  ${row.name}: 基线已更新`);
    else if (row.status === "error") {
      console.log(`  ${row.name}: 错误 ${row.error}`);
      failed += 1;
    } else {
      console.log(
        `  ${row.name}: ${row.status.toUpperCase()} 差异 ${(row.ratio * 100).toFixed(3)}%（${row.diffCount} px，通过线 ${(row.budget * 100).toFixed(1)}%）`,
      );
      if (row.status === "fail") failed += 1;
    }
  }
  if (failed > 0) {
    console.log(`\n${failed} 个目标超标，详见 diff 叠层图。`);
    process.exitCode = 1;
  } else {
    console.log("\n全部目标在阈值内。");
  }
}

main().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});

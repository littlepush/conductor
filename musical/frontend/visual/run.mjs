// 像素对比驱动脚本（方案 §4.7-4）。
//
// npm run visual       对设计稿定稿图对比（designs/web/ 的 PNG，terminal 皮肤）
// npm run visual:self  对自身历史基线回归（三皮肤基线，visual/baselines/<skin>/）
//   --update           更新 visual:self 基线（只允许在本里程碑定稿时执行）
//   --milestone <名>   报告输出目录名，默认 u1
//   --archive          定标证据归档：diff 叠层图 + 判定结论入库 visual/calibration/<里程碑>/
//
// 判定（详见 musical/README「视觉对比」一节）：
// - pixelmatch threshold=0.1，整图差异占比 ≤ 该目标的通过线（页面 1%，组件为定标地板）；
// - 偏差线（deviation）：经审阅确认的偏差清单目标（如 U3 的 S3 / S3.5），
//   占比 ≤ 偏差线时报 pass (偏差清单)——实测占比与 diff 叠层照常输出，可见性不丢；
//   超偏差线一律 fail。偏差线随清单冻结，上调须走新的偏差清单，不得直接改数值；
// - 结构断言：非背景像素包围盒四边偏差 ≤ 3px（U1 定标实测抗锯齿噪声上限），几何错误一票否决；
// - visual:self 用独立的自回归判定线（0.1%），不复用对设计稿的通过线。
// 报告按模式分文件（summary.designs.json / summary.self.json），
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
// 页面图通过线（方案 §4.7-4），组件图通过线以各目标 budget 为准（U1 定标噪声地板）
const MAX_DIFF_RATIO = 0.01;
// visual:self 自回归判定线：与对设计稿的 budget 无关，零漂移回归只允许亚像素级抖动
const SELF_MAX_DIFF_RATIO = 0.001;
// 结构断言容差：非背景像素包围盒四边各允许 3px——
// U1 定标实测：设计稿栅格器与 Chromium 在 15px 图标、9.5px 文字边缘的墨迹
// 位置差可达 3px（纯抗锯齿/字形定位差异，包围盒内几何逐像素核对一致）；
// 真正的几何错误（缺元素、整段错位、尺寸写错）都在 8px 以上，躲不掉 3px 线。
// 占比线管颜色漂移，几何错误由本断言 + 强制 diff 叠层图人工复核兜底。
const BBOX_TOLERANCE_PX = 3;
const INK_THRESHOLD = 32;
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
    archive: args.includes("--archive"),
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

/** 结构断言：非背景像素的包围盒。背景取四角像素，内容像素与背景色距离超 INK_THRESHOLD 即为墨迹。 */
function inkBBox(png) {
  const corner = (x, y) => {
    const i = (y * png.width + x) * 4;
    return [png.data[i], png.data[i + 1], png.data[i + 2]];
  };
  const w = png.width;
  const h = png.height;
  const bg = corner(0, 0);
  // 四角不一致（裁到了内容）时退回左上角色
  const isInk = (i) =>
    Math.abs(png.data[i] - bg[0]) > INK_THRESHOLD ||
    Math.abs(png.data[i + 1] - bg[1]) > INK_THRESHOLD ||
    Math.abs(png.data[i + 2] - bg[2]) > INK_THRESHOLD;
  let minX = Infinity;
  let minY = Infinity;
  let maxX = -1;
  let maxY = -1;
  for (let y = 0; y < h; y++) {
    for (let x = 0; x < w; x++) {
      if (isInk((y * w + x) * 4)) {
        if (x < minX) minX = x;
        if (x > maxX) maxX = x;
        if (y < minY) minY = y;
        if (y > maxY) maxY = y;
      }
    }
  }
  if (maxX < 0) return null;
  return { minX, minY, maxX, maxY };
}

/** 结构断言：实际与基准的墨迹包围盒四边偏差都在容差内。返回 null 表示通过，否则返回偏差说明。 */
function bboxDrift(actualPath, expectedPath, { flatten = false } = {}) {
  const actual = PNG.sync.read(readFileSync(actualPath));
  let expected = PNG.sync.read(readFileSync(expectedPath));
  if (flatten) expected = flattenOnto(expected, FLATTEN_BG);
  const a = inkBBox(actual);
  const b = inkBBox(expected);
  if (!a || !b) return a ? "基准图无内容" : b ? "实际截图无内容" : null;
  const drift = {
    left: Math.abs(a.minX - b.minX),
    top: Math.abs(a.minY - b.minY),
    right: Math.abs(a.maxX - b.maxX),
    bottom: Math.abs(a.maxY - b.maxY),
  };
  const bad = Object.entries(drift).filter(([, v]) => v > BBOX_TOLERANCE_PX);
  return bad.length === 0 ? null : `包围盒漂移：${bad.map(([k, v]) => `${k} ${v}px`).join("，")}`;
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
  const { mode, update, archive, milestone } = parseArgs();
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
        const flatten = target.kind === "component";
        const diffPath = path.join(reportDir, `${target.name}.diff.png`);
        const result = comparePngs(shotPath, benchmarkPath, diffPath, { flatten });
        const structure = bboxDrift(shotPath, benchmarkPath, { flatten });
        results.push({ name: target.name, budget: target.budget, deviation: target.deviation ?? null, diffPath, structure, ...result });
      } else {
        for (const skin of SELF_SKINS) {
          const { shotPath } = await shootTarget(browser, serverOrigin, target, reportDir, skin);
          const baselinePath = path.join(baselineDir, skin, `${target.name}.png`);
          if (update || !existsSync(baselinePath)) {
            mkdirSync(path.dirname(baselinePath), { recursive: true });
            writeFileSync(baselinePath, readFileSync(shotPath));
            results.push({ name: `${target.name} [${skin}]`, updated: true });
          } else {
            const diffPath = path.join(reportDir, `${target.name}.${skin}.diff.png`);
            const result = comparePngs(shotPath, baselinePath, diffPath);
            // 自回归判定线独立于对设计稿的 budget：零漂移回归只允许亚像素级抖动
            results.push({
              name: `${target.name} [${skin}]`,
              budget: SELF_MAX_DIFF_RATIO,
              diffPath,
              ...result,
            });
          }
        }
      }
    }
  } finally {
    await browser.close();
    await server.close();
  }

  // 摘要落盘 + 打印（按模式分文件，互不覆盖）
  const summary = results.map((r) => {
    if (r.updated) return { name: r.name, status: "baseline-updated" };
    if (r.error) return { name: r.name, status: "error", error: r.error, ratio: r.ratio };
    const budget = r.budget ?? MAX_DIFF_RATIO;
    const structureError = r.structure ?? null;
    const withinBudget = r.ratio <= budget;
    // 偏差线：仅经确认的偏差清单目标可有；在预算线与偏差线之间按清单通过
    const withinDeviation = r.deviation !== null && r.deviation !== undefined && r.ratio <= r.deviation;
    const pass = (withinBudget || withinDeviation) && structureError === null;
    return {
      name: r.name,
      status: pass ? (withinBudget ? "pass" : "pass-deviation") : "fail",
      ratio: Number(r.ratio.toFixed(5)),
      diffCount: r.diffCount,
      budget,
      deviation: r.deviation ?? null,
      structure: structureError ?? "pass",
    };
  });
  writeFileSync(
    path.join(reportDir, `summary.${mode}.json`),
    JSON.stringify(summary, null, 2),
  );

  // 定标证据归档（--archive）：diff 叠层图 + 判定结论入库，随里程碑留档
  if (archive && mode === "designs") {
    const calDir = path.join(FRONTEND_DIR, "visual", "calibration", milestone);
    mkdirSync(calDir, { recursive: true });
    for (const r of results) {
      if (r.updated || r.error) continue;
      if (r.diffPath && existsSync(r.diffPath)) {
        writeFileSync(path.join(calDir, `${r.name}.diff.png`), readFileSync(r.diffPath));
      }
      writeFileSync(
        path.join(calDir, `${r.name}.json`),
        JSON.stringify(
          {
            benchmark: TARGETS.find((t) => t.name === r.name)?.benchmark,
            ratio: Number(r.ratio.toFixed(5)),
            diffCount: r.diffCount,
            budget: r.budget,
            deviation: r.deviation ?? null,
            structure: r.structure ?? "pass",
            threshold: PIXELMATCH_THRESHOLD,
            archivedAt: new Date().toISOString(),
          },
          null,
          2,
        ),
      );
    }
  }

  console.log(`\n像素对比报告（mode=${mode}，threshold=${PIXELMATCH_THRESHOLD}）`);
  console.log(`报告目录：${reportDir}\n`);
  let failed = 0;
  for (const row of summary) {
    if (row.status === "baseline-updated") console.log(`  ${row.name}: 基线已更新`);
    else if (row.status === "error") {
      console.log(`  ${row.name}: 错误 ${row.error}`);
      failed += 1;
    } else {
      const structureNote = row.structure && row.structure !== "pass" ? `，结构断言失败：${row.structure}` : "";
      const deviationNote =
        row.status === "pass-deviation" ? `，偏差线 ${(row.deviation * 100).toFixed(1)}%（偏差清单）` : "";
      console.log(
        `  ${row.name}: ${row.status === "pass-deviation" ? "PASS (偏差清单)" : row.status.toUpperCase()} 差异 ${(row.ratio * 100).toFixed(3)}%（${row.diffCount} px，通过线 ${(row.budget * 100).toFixed(1)}%）${deviationNote}${structureNote}`,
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

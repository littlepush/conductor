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
// 输出到 $HOME/.agents/tmp/visual/<milestone>/，不进版本库。
// 只在开发机本地执行，不进 CI（CI 字体渲染差异不可控）。
//
// 基准图清晰度约定（走查批 G，2026-11-01）：设计定稿图改由 Penpot 导出，
// 统一为 1 倍清晰度（画板尺寸即图片尺寸）；页面截图仍为 2x。对比前把
// 2x 截图按 2×2 盒滤波降采样到 1x（normalizeToBenchmark），所有结构断言
// 阈值（包围盒 / 检查带 cluster）相应换算为逻辑 px。旧 2x 基准仍兼容
// （两边尺寸一致时不做归一化）。

import { mkdirSync, readFileSync, writeFileSync, existsSync } from "node:fs";
import { homedir } from "node:os";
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
// 结构断言容差（走查批 G 起统一为逻辑 px——2x 截图先归一化到基准尺寸再断言）：
// 非背景像素包围盒四边各允许 2 逻辑 px——U1 定标实测设计稿栅格器与 Chromium
// 的墨迹位置差 3 物理 px（=1.5 逻辑 px），降采样引入半像素舍入，取 2；
// 真正的几何错误（缺元素、整段错位、尺寸写错）都在 4 逻辑 px 以上，躲得掉。
// 占比线管颜色漂移，几何错误由包围盒 + 检查带 cluster 断言 + diff 叠层图复核兜底。
// 注意：全图包围盒对「内部重分布但四边不变」天然瞎（U4 审阅实测 S3.1 列重分布
// 90px 而四边全过），内部几何靠检查带断言（manifest bands，见 bandDrift）。
const BBOX_TOLERANCE_PX = 2;
const INK_THRESHOLD = 32;
// 检查带 cluster 容差：带内墨迹 cluster 的列向重心偏差上限（逻辑 px）。
// 定标（2026-10-28，U4 审阅案）：同一布局两次渲染的 cluster 重心差 ≤2 物理 px
// （=1 逻辑 px）；S3.1 列重分布案 cluster 漂移 69–90 逻辑 px。取 6 逻辑 px，
// 两类间 6 倍安全距离（原 12 物理 px 口径换算）。
const BAND_CLUSTER_TOLERANCE_PX = 6;
// cluster 合并间隙：带内逐列墨迹 profile 上小于该间隙的 run 视为同一 cluster。
// 取值覆盖 "v0.1.0 · p1" 内部最大字间隙（11 物理 px ≈ 5.5 逻辑 px），
// 同时小于列间距（≥14 逻辑 px）。
const BAND_CLUSTER_GAP_PX = 8;
// 带内 cluster 最小墨量（列 × 行计数，随归一化后的 1x 带高减半：原 40 物理 px）。
const BAND_CLUSTER_MIN_INK = 20;
// 【限制，2026-10-28 U5 审阅登记】bandDrift 比对的是带内 cluster 的列向（x 向）
// 重心，对「同 x 剖面多行聚成一簇」的纵向行带重分布天然不可见（U5 案：右栏
// 字段行距 30 写成 21.5，四边包围盒与横向 cluster 全过）。纵向行距错误须以
// 逐行窄带（每行一个 band）声明兜底——行在各自窄带内的 y 位置由整图占比与
// 包围盒 top/bottom 约束，行距错会表现为相邻窄带的整体错位漂移。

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

/** 2×2 盒滤波降采样一半（2x 截图 → 1x 基准空间）；宽高为奇数时向下取整丢末行/列。 */
function downscaleHalf(png) {
  const w = Math.floor(png.width / 2);
  const h = Math.floor(png.height / 2);
  const out = new PNG({ width: w, height: h });
  for (let y = 0; y < h; y++) {
    for (let x = 0; x < w; x++) {
      const a = (y * 2 * png.width + x * 2) * 4;
      const b = a + 4;
      const c = a + png.width * 4;
      const d = c + 4;
      const o = (y * w + x) * 4;
      for (let ch = 0; ch < 4; ch++) {
        out.data[o + ch] = Math.round(
          (png.data[a + ch] + png.data[b + ch] + png.data[c + ch] + png.data[d + ch]) / 4,
        );
      }
    }
  }
  return out;
}

/**
 * 归一化到基准空间：截图 2x、基准 1x（走查批 G 起的约定）时把截图降采样一半；
 * 两边同尺寸原样返回；其余比例仍由调用方按尺寸错误报出。
 */
function normalizeToBenchmark(png, benchmark) {
  if (png.width === benchmark.width && png.height === benchmark.height) {
    return { png, scaled: false };
  }
  if (png.width === benchmark.width * 2 && png.height === benchmark.height * 2) {
    return { png: downscaleHalf(png), scaled: true };
  }
  return { png, scaled: false };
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
  const actualRaw = PNG.sync.read(readFileSync(actualPath));
  let expected = PNG.sync.read(readFileSync(expectedPath));
  if (flatten) expected = flattenOnto(expected, FLATTEN_BG);
  const { png: normalized } = normalizeToBenchmark(actualRaw, expected);
  const actual = normalized;
  if (actual.width !== expected.width || actual.height !== expected.height) {
    return {
      error: `尺寸不一致：实际 ${actualRaw.width}×${actualRaw.height}，基准 ${expected.width}×${expected.height}`,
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
function bboxDrift(actualPath, expectedPath, { flatten = false, tolerance = BBOX_TOLERANCE_PX } = {}) {
  const actualRaw = PNG.sync.read(readFileSync(actualPath));
  let expected = PNG.sync.read(readFileSync(expectedPath));
  if (flatten) expected = flattenOnto(expected, FLATTEN_BG);
  const { png: actual } = normalizeToBenchmark(actualRaw, expected);
  const a = inkBBox(actual);
  const b = inkBBox(expected);
  if (!a || !b) return a ? "基准图无内容" : b ? "实际截图无内容" : null;
  const drift = {
    left: Math.abs(a.minX - b.minX),
    top: Math.abs(a.minY - b.minY),
    right: Math.abs(a.maxX - b.maxX),
    bottom: Math.abs(a.maxY - b.maxY),
  };
  const bad = Object.entries(drift).filter(([, v]) => v > tolerance);
  return bad.length === 0 ? null : `包围盒漂移：${bad.map(([k, v]) => `${k} ${v}px`).join("，")}`;
}

/**
 * 检查带 cluster 断言（内部重分布检测）：对 manifest 声明的水平带（逻辑 y 区间），
 * 分别在基准与实际截图的带内统计逐列墨迹 profile，聚成 cluster（<16px 间隙合并，
 * 墨量 <40 列的 run 丢弃），再比对 cluster 数量与各 cluster 的列向重心。
 * 包围盒只管四边，带内整列错位（如 S3.1 指标列重分布 90px）由本断言抓——
 * 方法等价于审阅方的人工行带墨迹扫描，自动化为门禁。
 * bboxTolerance：包围盒四边容差（物理 px），manifest 可按目标覆盖——U6 定标实证
 * 同一 chrome 在不同基准导出间的墨缘抖动可达 6px（S2 系列 » 图标跨导出 2845/2850/2851），
 * 超过 U1 冻结的 3px 全局容差；缺省仍 3，覆盖须在 calibration/<里程碑>/README 留证据。
 */
function bandClusters(png, y0, y1, x0 = 0, x1 = png.width) {
  const w = png.width;
  // 带内众数色作背景（逐带取，避开顶栏/面板色与页面底色差异）
  const hist = new Map();
  for (let y = y0; y < y1; y++) {
    for (let x = x0; x < x1; x += 2) {
      const i = (y * w + x) * 4;
      const key = ((png.data[i] >> 4) << 8) | ((png.data[i + 1] >> 4) << 4) | (png.data[i + 2] >> 4);
      hist.set(key, (hist.get(key) ?? 0) + 1);
    }
  }
  let modeKey = 0;
  let modeN = 0;
  for (const [k, n] of hist) {
    if (n > modeN) {
      modeN = n;
      modeKey = k;
    }
  }
  const bg = [((modeKey >> 8) & 15) * 17, ((modeKey >> 4) & 15) * 17, (modeKey & 15) * 17];
  const counts = new Array(x1 - x0).fill(0);
  for (let y = y0; y < y1; y++) {
    for (let x = x0; x < x1; x++) {
      const i = (y * w + x) * 4;
      const d =
        Math.abs(png.data[i] - bg[0]) + Math.abs(png.data[i + 1] - bg[1]) + Math.abs(png.data[i + 2] - bg[2]);
      if (d > INK_THRESHOLD) counts[x - x0] += 1;
    }
  }
  const clusters = [];
  let start = -1;
  let ink = 0;
  let weighted = 0;
  const flush = () => {
    if (start >= 0 && ink >= BAND_CLUSTER_MIN_INK) {
      clusters.push({ center: weighted / ink + x0, ink });
    }
    start = -1;
    ink = 0;
    weighted = 0;
  };
  for (let x = 0; x < counts.length; x++) {
    if (counts[x] > 0) {
      if (start < 0) start = x;
      ink += counts[x];
      weighted += counts[x] * x;
    } else if (start >= 0) {
      // 间隙小于合并阈值的后续 run 仍并入本 cluster：先不 flush，看下一处有墨的列
      const lookAhead = Math.min(x + BAND_CLUSTER_GAP_PX, counts.length);
      let hasMore = false;
      for (let xa = x + 1; xa < lookAhead; xa++) {
        if (counts[xa] > 0) {
          hasMore = true;
          break;
        }
      }
      if (!hasMore) flush();
    }
  }
  flush();
  return clusters;
}

/**
 * bands 声明：[y0, y1] 或 [y0, y1, x0, x1]（逻辑 px）；带 x 区间时只在该矩形内统计
 * （抽屉浮层页用——页面侧内容会被 scrim 压暗、墨迹mask不稳，只锁浮层内部几何）。
 * cluster 数差 1 且多余方墨量 < 带总墨量 15% 时按抗锯齿阈值边界处理（双色文字间隙
 * 在某些渲染里恰过/不过 ink 阈值），丢弃该 cluster 后比对；更大数量差一律失败。
 */
function bandDrift(actualPath, expectedPath, bands, { flatten = false } = {}) {
  if (!bands || bands.length === 0) return null;
  const actualRaw = PNG.sync.read(readFileSync(actualPath));
  let expected = PNG.sync.read(readFileSync(expectedPath));
  if (flatten) expected = flattenOnto(expected, FLATTEN_BG);
  const { png: actual } = normalizeToBenchmark(actualRaw, expected);
  // 基准若仍是旧 2x 导出，也归一到 1x（1x 基准尺寸不变原样返回）
  const normExpected = normalizeToBenchmark(expected, actual).png;
  expected = normExpected;
  for (const band of bands) {
    const [y0, y1] = band;
    const [x0, x1] = band.length >= 4 ? [band[2], band[3]] : [0, null];
    const region = x1 === null ? `y${y0}-${y1}` : `y${y0}-${y1} x${x0}-${x1}`;
    const a = bandClusters(actual, y0, y1, x0, x1 === null ? actual.width : x1);
    const b = bandClusters(expected, y0, y1, x0, x1 === null ? expected.width : x1);
    // 数量差 ≤1 时：尝试从较长列表删除每个位置，取「最大配对漂移最小」的对齐；
    // 多余 cluster 墨量 > 带总墨量 15% 的位置不参与删除（真缺元素不许蒙混）。
    let aList = a;
    let bList = b;
    if (a.length !== b.length) {
      const more = a.length > b.length ? a : b;
      const less = a.length > b.length ? b : a;
      const totalInk = more.reduce((sum, c) => sum + c.ink, 0);
      let best = null;
      if (more.length - less.length === 1) {
        for (let drop = 0; drop < more.length; drop++) {
          if (more[drop].ink > totalInk * 0.15) continue;
          const trimmed = more.filter((_, i) => i !== drop);
          let worst = 0;
          for (let i = 0; i < less.length; i++) {
            worst = Math.max(worst, Math.abs(trimmed[i].center - less[i].center));
          }
          if (best === null || worst < best.worst) best = { worst, trimmed };
        }
      }
      if (best === null) {
        return `检查带 ${region}：cluster 数 ${a.length} vs 基准 ${b.length}`;
      }
      if (a.length > b.length) {
        aList = best.trimmed;
      } else {
        bList = best.trimmed;
      }
    }
    for (let i = 0; i < aList.length; i++) {
      const driftPx = Math.abs(aList[i].center - bList[i].center);
      if (driftPx > BAND_CLUSTER_TOLERANCE_PX) {
        return `检查带 ${region}：cluster#${i} 重心漂移 ${driftPx.toFixed(1)} 逻辑 px`;
      }
    }
  }
  return null;
}

async function shootTarget(browser, serverOrigin, target, reportDir, skin) {
  const benchmarkPath = path.join(REPO_ROOT, target.benchmark);
  const benchmarkPng = PNG.sync.read(readFileSync(benchmarkPath));

  const context = await browser.newContext({
    viewport:
      target.kind === "page"
        ? // 解剖规范图（S3.3.1/2/3）非标视口：manifest 可按目标覆盖，缺省 1440×900
          (target.viewport ?? PAGE_VIEWPORT)
        : {
            width: benchmarkPng.width,
            height: benchmarkPng.height,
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

  const fixtureParam = target.query ? `?${target.query}` : target.fixture ? `?fixture=${target.fixture}` : "";
  await page.goto(`${serverOrigin}/${fixtureParam}#${target.hash}`, { waitUntil: "networkidle" });
  await waitStable(page);

  const shotPath = path.join(reportDir, `${target.name}${skin ? `.${skin}` : ""}.actual.png`);
  if (target.kind === "page") {
    await page.screenshot({ path: shotPath });
    if (target.name === "S3.7" && !skin) await verifyStatisticsPage(page);
  } else {
    // 组件容器尺寸 = 基准图尺寸（走查批 G 起基准为 1x 逻辑像素，即 CSS 尺寸）。
    // 容器按该 CSS 尺寸布局，dsf=2 整视口截图后按物理像素精确裁剪（基准 ×2）：
    // 内容从页面原点排布，多出的整行在底部裁掉，输出 2x 与基准同比例。
    await page.evaluate(({ w, h }) => {
      const el = document.querySelector("[data-visual]");
      if (el) {
        el.style.width = `${w}px`;
        el.style.height = `${h}px`;
      }
    }, { w: benchmarkPng.width, h: benchmarkPng.height });
    await page.waitForTimeout(50);
    const rawPath = shotPath.replace(/\.png$/, ".raw.png");
    await page.screenshot({ path: rawPath });
    const raw = PNG.sync.read(readFileSync(rawPath));
    const cropW = benchmarkPng.width * 2;
    const cropH = benchmarkPng.height * 2;
    const cropped = new PNG({ width: cropW, height: cropH });
    PNG.bitblt(raw, cropped, 0, 0, cropW, cropH, 0, 0);
    writeFileSync(shotPath, PNG.sync.write(cropped));
  }
  await context.close();
  return { benchmarkPath, shotPath };
}

async function verifyStatisticsPage(page) {
  const layout = await page.evaluate(() => {
    const groups = document.querySelector('[aria-label="Token categories by provider"] [class*="providerGroups"]');
    const main = groups?.closest("main");
    const scrollers = main?.querySelectorAll(".overlay-scroll");
    const scroller = scrollers?.[0];
    if (!scroller || !groups) return null;
    return {
      scrollContainers: scrollers.length,
      outerScrollable: scroller.scrollHeight > scroller.clientHeight,
      nativeScrollbar: getComputedStyle(scroller).scrollbarWidth,
      innerOverflow: getComputedStyle(groups).overflowY,
      horizontalOverflow: document.documentElement.scrollWidth > innerWidth,
    };
  });
  if (!layout || layout.scrollContainers !== 1 || !layout.outerScrollable || layout.nativeScrollbar !== "none" || layout.innerOverflow === "auto" || layout.horizontalOverflow) {
    throw new Error(`S3.7: invalid scroll layout ${JSON.stringify(layout)}`);
  }
  if (await page.locator('[aria-label="Token categories by provider"] [class*="providerHead"]').count() !== 4) {
    throw new Error("S3.7: four providers were not rendered");
  }
  const numericValuesFit = await page.locator('[aria-label="Token categories by provider"] [class*="typeRow"] strong').evaluateAll((values) =>
    values.every((value) => value.scrollWidth <= value.clientWidth),
  );
  if (!numericValuesFit) throw new Error("S3.7: a provider token value is clipped");
  const scroller = page.locator('[aria-label="Token categories by provider"]').locator('xpath=ancestor::main').locator('.overlay-scroll');
  const widthBefore = await scroller.evaluate((element) => element.clientWidth);
  const thumb = scroller.locator('xpath=following-sibling::*[1]');
  const scrollerBox = await scroller.boundingBox();
  if (!scrollerBox) throw new Error("S3.7: settings scroll area is missing");
  await page.mouse.move(scrollerBox.x + scrollerBox.width / 2, scrollerBox.y + scrollerBox.height / 2);
  const thumbBox = await thumb.boundingBox();
  if (!thumbBox || await thumb.evaluate((element) => getComputedStyle(element).opacity) === "0") {
    throw new Error("S3.7: overlay thumb is not visible on hover");
  }
  await page.mouse.move(thumbBox.x + thumbBox.width / 2, thumbBox.y + thumbBox.height / 2);
  await page.mouse.down();
  await page.mouse.move(thumbBox.x + thumbBox.width / 2, thumbBox.y + thumbBox.height / 2 + 80, { steps: 5 });
  await page.mouse.up();
  const drag = await scroller.evaluate((element) => ({ top: element.scrollTop, width: element.clientWidth }));
  if (drag.top <= 0 || drag.width !== widthBefore) throw new Error(`S3.7: overlay thumb drag failed ${JSON.stringify(drag)}`);
  await page.getByRole("tab", { name: "30d" }).click();
  if (await page.getByText("20.9B").count() === 0 || await page.locator('[class*="trendColumn"]').count() !== 30) {
    throw new Error("S3.7: the 30-day data did not render");
  }
  await page.getByLabel("Trend grouping").selectOption("rolling");
  await page.setViewportSize({ width: 820, height: 900 });
  const narrow = await page.evaluate(() => {
    const grid = document.querySelector('[class*="chartGrid"]');
    return { columns: grid ? getComputedStyle(grid).gridTemplateColumns.split(" ").length : 0, horizontalOverflow: document.documentElement.scrollWidth > innerWidth };
  });
  if (narrow.columns !== 1 || narrow.horizontalOverflow) throw new Error(`S3.7: invalid narrow layout ${JSON.stringify(narrow)}`);
  await page.evaluate(() => localStorage.setItem("conductor.skin", "paper"));
  await page.reload({ waitUntil: "networkidle" });
  await waitStable(page);
  const paperBg = await page.evaluate(() => getComputedStyle(document.documentElement).getPropertyValue("--bg-base").trim());
  if (paperBg.toLowerCase() !== "#f2f0e9") throw new Error(`S3.7: paper skin did not render (${paperBg})`);
}

async function main() {
  const { mode, update, archive, milestone } = parseArgs();
  const reportDir = path.join(homedir(), ".agents", "tmp", "visual", milestone);
  mkdirSync(reportDir, { recursive: true });
  const baselineDir = path.join(FRONTEND_DIR, "visual", "baselines");

  const server = await createServer({
    root: FRONTEND_DIR,
    // 显式绑 127.0.0.1：新版本 vite 默认只绑 localhost（::1），页面走 127.0.0.1 会拒连
    server: { port: 5199, strictPort: true, host: "127.0.0.1" },
    logLevel: "warn",
  });
  await server.listen();
  const serverOrigin = "http://127.0.0.1:5199";

  const profile = process.env.CONDUCTOR_BROWSER_PROFILE;
  const persistent = profile ? await chromium.launchPersistentContext(profile, { channel: "chrome", headless: false }) : null;
  const browser = persistent ? persistent.browser() : await chromium.launch();
  const targets = process.env.VISUAL_TARGETS?.split(",");
  if (targets?.some((name) => !TARGETS.some((target) => target.name === name))) {
    await browser.close();
    await server.close();
    throw new Error("VISUAL_TARGETS contains an unknown target");
  }
  const results = [];

  try {
    for (const target of TARGETS.filter((target) => !targets || targets.includes(target.name))) {
      if (mode === "designs") {
        const { benchmarkPath, shotPath } = await shootTarget(browser, serverOrigin, target, reportDir, null);
        const flatten = target.kind === "component";
        const diffPath = path.join(reportDir, `${target.name}.diff.png`);
        const result = comparePngs(shotPath, benchmarkPath, diffPath, { flatten });
        const structure = [
          bboxDrift(shotPath, benchmarkPath, { flatten, tolerance: target.bboxTolerance ?? BBOX_TOLERANCE_PX }),
          bandDrift(shotPath, benchmarkPath, target.bands, { flatten }),
        ]
          .filter(Boolean)
          .join("；") || null;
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

// Capture each visual target, compare it with the approved image, and report
// pixel and structural differences. Existing per-target budgets, deviation
// limits, and geometry tolerances are defined in manifest.mjs and must not be
// raised to hide a design mismatch.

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

const PIXELMATCH_THRESHOLD = 0.1;
const MAX_DIFF_RATIO = 0.01;
const SELF_MAX_DIFF_RATIO = 0.001;
const BBOX_TOLERANCE_PX = 2;
const INK_THRESHOLD = 32;
const BAND_CLUSTER_TOLERANCE_PX = 6;
const BAND_CLUSTER_GAP_PX = 8;
const BAND_CLUSTER_MIN_INK = 20;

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

/** Wait for fonts and two animation frames to remove capture timing noise. */
async function waitStable(page) {
  await page.evaluate(async () => {
    await document.fonts.ready;
    await new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve)));
  });
  await page.waitForTimeout(100);
}

/** Downsample a 2x capture into 1x reference space with a 2x2 box filter. */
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
      error: `Size mismatch: actual ${actualRaw.width}×${actualRaw.height}, reference ${expected.width}×${expected.height}`,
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

/** Return the bounds of pixels that differ from the corner background. */
function inkBBox(png) {
  const corner = (x, y) => {
    const i = (y * png.width + x) * 4;
    return [png.data[i], png.data[i + 1], png.data[i + 2]];
  };
  const w = png.width;
  const h = png.height;
  const bg = corner(0, 0);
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

/** Return null when all content-bound edges stay within the tolerance. */
function bboxDrift(actualPath, expectedPath, { flatten = false, tolerance = BBOX_TOLERANCE_PX } = {}) {
  const actualRaw = PNG.sync.read(readFileSync(actualPath));
  let expected = PNG.sync.read(readFileSync(expectedPath));
  if (flatten) expected = flattenOnto(expected, FLATTEN_BG);
  const { png: actual } = normalizeToBenchmark(actualRaw, expected);
  const a = inkBBox(actual);
  const b = inkBBox(expected);
  if (!a || !b) return a ? "The reference image has no content" : b ? "The actual capture has no content" : null;
  const drift = {
    left: Math.abs(a.minX - b.minX),
    top: Math.abs(a.minY - b.minY),
    right: Math.abs(a.maxX - b.maxX),
    bottom: Math.abs(a.maxY - b.maxY),
  };
  const bad = Object.entries(drift).filter(([, v]) => v > tolerance);
  return bad.length === 0 ? null : `Content bounds drift: ${bad.map(([k, v]) => `${k} ${v}px`).join(", ")}`;
}

/**
 */
function bandClusters(png, y0, y1, x0 = 0, x1 = png.width) {
  const w = png.width;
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
 */
function bandDrift(actualPath, expectedPath, bands, { flatten = false } = {}) {
  if (!bands || bands.length === 0) return null;
  const actualRaw = PNG.sync.read(readFileSync(actualPath));
  let expected = PNG.sync.read(readFileSync(expectedPath));
  if (flatten) expected = flattenOnto(expected, FLATTEN_BG);
  const { png: actual } = normalizeToBenchmark(actualRaw, expected);
  const normExpected = normalizeToBenchmark(expected, actual).png;
  expected = normExpected;
  for (const band of bands) {
    const [y0, y1] = band;
    const [x0, x1] = band.length >= 4 ? [band[2], band[3]] : [0, null];
    const region = x1 === null ? `y${y0}-${y1}` : `y${y0}-${y1} x${x0}-${x1}`;
    const a = bandClusters(actual, y0, y1, x0, x1 === null ? actual.width : x1);
    const b = bandClusters(expected, y0, y1, x0, x1 === null ? expected.width : x1);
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
        return `Inspection band ${region}: ${a.length} clusters vs ${b.length} in the reference`;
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
        return `Inspection band ${region}: cluster ${i} center drifted ${driftPx.toFixed(1)} logical px`;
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
        ? // Anatomy targets can override the default 1440×900 viewport.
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
    const rows = document.querySelector('[aria-label="Provider usage"] [class*="providerRows"]');
    const main = rows?.closest("main");
    const scrollers = main?.querySelectorAll(".overlay-scroll");
    const scroller = scrollers?.[0];
    if (!scroller || !rows) return null;
    return {
      scrollContainers: scrollers.length,
      outerScrollable: scroller.scrollHeight > scroller.clientHeight,
      nativeScrollbar: getComputedStyle(scroller).scrollbarWidth,
      innerOverflow: getComputedStyle(rows).overflowY,
      horizontalOverflow: document.documentElement.scrollWidth > innerWidth,
    };
  });
  if (!layout || layout.scrollContainers !== 1 || !layout.outerScrollable || layout.nativeScrollbar !== "none" || layout.innerOverflow === "auto" || layout.horizontalOverflow) {
    throw new Error(`S3.7: invalid scroll layout ${JSON.stringify(layout)}`);
  }
  if (await page.locator('[aria-label="Provider usage"] [class*="providerDetails"]').count() !== 4) {
    throw new Error("S3.7: four providers were not rendered");
  }
  const numericValuesFit = await page.locator('[aria-label="Provider usage"] [class*="providerDetails"] summary strong').evaluateAll((values) =>
    values.every((value) => value.scrollWidth <= value.clientWidth),
  );
  if (!numericValuesFit) throw new Error("S3.7: a provider token value is clipped");
  const scroller = page.locator('[aria-label="Provider usage"]').locator('xpath=ancestor::main').locator('.overlay-scroll');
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
  if (await page.getByText("5.42M").count() === 0 || await page.locator('[aria-label="Token trend"] [class*="chartColumn"]').count() !== 30) {
    throw new Error("S3.7: the 30-day data did not render");
  }
  await page.getByLabel("Trend grouping").selectOption("rolling");
  await page.setViewportSize({ width: 820, height: 900 });
  const narrow = await page.evaluate(() => {
    const grid = document.querySelector('[class*="mainGrid"]');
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
          .join("; ") || null;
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

  const summary = results.map((r) => {
    if (r.updated) return { name: r.name, status: "baseline-updated" };
    if (r.error) return { name: r.name, status: "error", error: r.error, ratio: r.ratio };
    const budget = r.budget ?? MAX_DIFF_RATIO;
    const structureError = r.structure ?? null;
    const withinBudget = r.ratio <= budget;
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

  console.log(`\nVisual comparison report (mode=${mode}, threshold=${PIXELMATCH_THRESHOLD})`);
  console.log(`Report directory: ${reportDir}\n`);
  let failed = 0;
  for (const row of summary) {
    if (row.status === "baseline-updated") console.log(`  ${row.name}: baseline updated`);
    else if (row.status === "error") {
      console.log(`  ${row.name}: error ${row.error}`);
      failed += 1;
    } else {
      const structureNote = row.structure && row.structure !== "pass" ? `, structural assertion failed: ${row.structure}` : "";
      const deviationNote =
        row.status === "pass-deviation" ? `, deviation limit ${(row.deviation * 100).toFixed(1)}%` : "";
      console.log(
        `  ${row.name}: ${row.status === "pass-deviation" ? "PASS (approved deviation)" : row.status.toUpperCase()} diff ${(row.ratio * 100).toFixed(3)}% (${row.diffCount} px, pass limit ${(row.budget * 100).toFixed(1)}%)${deviationNote}${structureNote}`,
      );
      if (row.status === "fail") failed += 1;
    }
  }
  if (failed > 0) {
    console.log(`\n${failed} targets exceeded their limits; inspect the diff images.`);
    process.exitCode = 1;
  } else {
    console.log("\nAll targets are within their limits.");
  }
}

main().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});

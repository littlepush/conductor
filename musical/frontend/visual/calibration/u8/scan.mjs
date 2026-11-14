// S3.3 定稿图几何扫描：从基准 PNG 里抠画布节点的位置证据（像素级）。
// 扫描 accent（#4AFF8A）与 err（#FF5F5F）色块，聚类成包围盒输出——
// 选中节点描边（clara_review）、ENTRY 标记、END 胶囊、产物徽章都是 accent；
// FAILED 胶囊是 err。物理像素 = 逻辑像素 × 2（页面图 2 倍导出）。
// 用法：node visual/calibration/u8/scan.mjs

import { readFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

import pngpkg from "pngjs";

const { PNG } = pngpkg;

const REPO_ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../../..");
// 仓库根：calibration 在 musical/frontend/visual/calibration/u8/ 下，向上四级
const ROOT = path.resolve(REPO_ROOT, "../..");
const PNG_PATH = path.join(ROOT, "designs/web/screens/S3.3-template-editor.png");

function closeTo(r, g, b, target, tolerance = 24) {
  return (
    Math.abs(r - target[0]) <= tolerance &&
    Math.abs(g - target[1]) <= tolerance &&
    Math.abs(b - target[2]) <= tolerance
  );
}

const png = PNG.sync.read(readFileSync(PNG_PATH));
const { width, height, data } = png;

const ACCENT = [0x4a, 0xff, 0x8a];
const ERR = [0xff, 0x5f, 0x5f];

function maskFor(target) {
  const mask = new Uint8Array(width * height);
  for (let i = 0; i < width * height; i += 1) {
    const o = i * 4;
    if (closeTo(data[o], data[o + 1], data[o + 2], target)) {
      mask[i] = 1;
    }
  }
  return mask;
}

/** 逐行 run 聚类成包围盒（gap 内合并）。 */
function clusterBoxes(mask, minRun = 4) {
  const boxes = [];
  const merge = (x0, x1, y) => {
    for (const box of boxes) {
      if (y <= box.y1 + 3 && x1 >= box.x0 - 3 && x0 <= box.x1 + 3) {
        box.x0 = Math.min(box.x0, x0);
        box.x1 = Math.max(box.x1, x1);
        box.y1 = y;
        return;
      }
    }
    boxes.push({ x0, x1, y0: y, y1: y });
  };
  for (let y = 0; y < height; y += 1) {
    let runStart = -1;
    for (let x = 0; x <= width; x += 1) {
      const on = x < width && mask[y * width + x] === 1;
      if (on && runStart < 0) runStart = x;
      if (!on && runStart >= 0) {
        if (x - runStart >= minRun) merge(runStart, x - 1, y);
        runStart = -1;
      }
    }
  }
  return boxes
    .map((box) => ({ ...box, w: box.x1 - box.x0 + 1, h: box.y1 - box.y0 + 1 }))
    .filter((box) => box.w * box.h >= 30);
}

for (const [label, target] of [["ACCENT", ACCENT], ["ERR", ERR]]) {
  const boxes = clusterBoxes(maskFor(target));
  console.log(`\n== ${label} 色块包围盒（物理 px /2 = 逻辑 px）==`);
  for (const box of boxes) {
    console.log(
      `x ${(box.x0 / 2).toFixed(1)}..${(box.x1 / 2).toFixed(1)}  y ${(box.y0 / 2).toFixed(1)}..${(box.y1 / 2).toFixed(1)}  w ${(box.w / 2).toFixed(1)} h ${(box.h / 2).toFixed(1)}`,
    );
  }
}

// ---- 第二遍：border-subtle 色（#1D281D）扫描全部节点边框 ----
// 节点底 bg-panel（#0E140E）与画布底不同，先把「比画布底亮一档」的像素做成墨 mask，
// 再找 190×79 量级（容差 ±6）的矩形框。
const BG_BASE = [0x0a, 0x0e, 0x0a];
const ink = new Uint8Array(width * height);
for (let i = 0; i < width * height; i += 1) {
  const o = i * 4;
  const d =
    Math.abs(data[o] - BG_BASE[0]) + Math.abs(data[o + 1] - BG_BASE[1]) + Math.abs(data[o + 2] - BG_BASE[2]);
  if (d > 36) ink[i] = 1;
}
// 逐行 run（≥40 物理 px）聚类成盒，找节点尺寸的横边
const runs = [];
for (let y = 0; y < height; y += 1) {
  let start = -1;
  for (let x = 0; x <= width; x += 1) {
    const on = x < width && ink[y * width + x] === 1;
    if (on && start < 0) start = x;
    if (!on && start >= 0) {
      if (x - start >= 40) runs.push({ x0: start, x1: x - 1, y });
      start = -1;
    }
  }
}
// 节点横边 ≈ 380±60 物理 px 宽；打印所有候选横边人工配对
const hEdges = runs.filter((run) => run.x1 - run.x0 >= 300 && run.x1 - run.x0 <= 460);
console.log("\n== 候选横边（逻辑 px：x 起点..终点 @ y）==");
for (const edge of hEdges) {
  console.log(`x ${(edge.x0 / 2).toFixed(1)}..${(edge.x1 / 2).toFixed(1)} @ y ${(edge.y / 2).toFixed(1)}  w ${((edge.x1 - edge.x0) / 2).toFixed(1)}`);
}


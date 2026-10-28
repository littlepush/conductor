// S3.3.1 / S3.3.2 / S3.3.3 解剖定稿图的几何扫描：找列的 x 边界与行 y 位置。
// 用法：node visual/calibration/u8/scan-anatomy.mjs <图名>
//   图名: s3-3-1 | s3-3-2 | s3-3-3

import { readFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

import pngpkg from "pngjs";

const { PNG } = pngpkg;
const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../../..", "../..");

const FILES = {
  "s3-3-1": "designs/web/screens/S3.3.1-Step_Inspector解剖-agent步骤.png",
  "s3-3-2": "designs/web/screens/S3.3.2-Step_Inspector解剖-human步骤.png",
  "s3-3-3": "designs/web/screens/S3.3.3-List_Editor控件状态.png",
};

const which = process.argv[2] ?? "s3-3-1";
const png = PNG.sync.read(readFileSync(path.join(ROOT, FILES[which])));
const { width, height, data } = png;
console.log(`${which}: ${width}x${height} 物理（逻辑 ${width / 2}x${height / 2}）`);

// 背景 = 四角众数；墨 = 与背景色距离 > 32
const corner = [data[0], data[1], data[2]];
const isInk = (o) =>
  Math.abs(data[o] - corner[0]) + Math.abs(data[o + 1] - corner[1]) + Math.abs(data[o + 2] - corner[2]) > 32;

// 逐列墨量（采样每 2 行）
const colInk = new Array(width).fill(0);
for (let y = 0; y < height; y += 2) {
  for (let x = 0; x < width; x += 1) {
    if (isInk((y * width + x) * 4)) colInk[x] += 1;
  }
}
// 连续有墨的列段（间隙 >8 物理 px 切分）——找列的 x 区间
const segments = [];
let start = -1;
for (let x = 0; x <= width; x += 1) {
  const on = x < width && colInk[x] > 4;
  if (on && start < 0) start = x;
  if (!on && start >= 0) {
    if (x - start > 16) segments.push({ x0: start, x1: x - 1 });
    start = -1;
  }
}
console.log("\n列段（逻辑 px）：");
for (const seg of segments) {
  console.log(`x ${(seg.x0 / 2).toFixed(1)} .. ${(seg.x1 / 2).toFixed(1)}  w ${((seg.x1 - seg.x0) / 2).toFixed(1)}`);
}

// 逐行墨量
const rowInk = new Array(height).fill(0);
for (let y = 0; y < height; y += 1) {
  for (let x = 0; x < width; x += 4) {
    if (isInk((y * width + x) * 4)) rowInk[y] += 1;
  }
}
const rows = [];
let rstart = -1;
for (let y = 0; y <= height; y += 1) {
  const on = y < height && rowInk[y] > 6;
  if (on && rstart < 0) rstart = y;
  if (!on && rstart >= 0) {
    if (y - rstart > 6) rows.push({ y0: rstart, y1: y - 1 });
    rstart = -1;
  }
}
console.log("\n行段（逻辑 px，前 40 段）：");
for (const row of rows.slice(0, 40)) {
  console.log(`y ${(row.y0 / 2).toFixed(1)} .. ${(row.y1 / 2).toFixed(1)}  h ${((row.y1 - row.y0) / 2).toFixed(1)}`);
}

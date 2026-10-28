// S2 系列基准图的几何扫描：提取时间线条目卡矩形（顶/底/高，逻辑 px）。
// 判定：行内 x 740..3000 物理区间「非页面底色」像素占比 >80% 视为卡行；
// 页面底色 bg-base=(10,14,10)，卡底色 bg-panel=(14,20,14)，文字/描边也计入卡区。
// 用法：node visual/calibration/u6/scan-geometry.mjs <png路径> [x0] [x1]

import { readFileSync } from "node:fs";

import { PNG } from "pngjs";

const png = PNG.sync.read(readFileSync(process.argv[2]));
const X0 = Number(process.argv[3] ?? 740);
const X1 = Number(process.argv[4] ?? 3000);

const BG = [10, 14, 10];
const isBg = (i) =>
  Math.abs(png.data[i] - BG[0]) + Math.abs(png.data[i + 1] - BG[1]) + Math.abs(png.data[i + 2] - BG[2]) < 12;

const runs = [];
let run = -1;
for (let y = 60; y < png.height - 4; y++) {
  let n = 0;
  let total = 0;
  for (let x = X0; x < X1; x += 2) {
    total += 1;
    if (!isBg((y * png.width + x) * 4)) {
      n += 1;
    }
  }
  const card = n / total > 0.8;
  if (card && run < 0) {
    run = y;
  }
  if (!card && run >= 0) {
    runs.push([run, y]);
    run = -1;
  }
}
if (run >= 0) {
  runs.push([run, png.height - 4]);
}

for (const [a, b] of runs) {
  console.log(`card ${(a / 2).toFixed(1)}..${(b / 2).toFixed(1)}  h=${((b - a) / 2).toFixed(1)}`);
}

// S3.1 几何核验扫描脚本（2026-10-28 审阅整改用）
// 用法：cd musical/frontend && node ../visual/calibration/u4/scan-geometry.mjs
// 方法：对设计稿 PNG 做行带墨迹扫描（逐列 ink 计数 + run 合并），输出各元素锚点。
// 纪律：几何证据一律以本脚本（或同法）对 PNG 的实测为准；文字文档尺寸表与
// PNG 冲突时以 PNG 为准并记录（本案例：components.md 尺寸表 571/746/836/901/972
// 与 PNG 实测 570.5/677/745.5/820.5/901.5 不符，曾致列位整体右移 69–90px）。
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import path from "node:path";
import { fileURLToPath } from "node:url";

// 仓库根 = 本文件 ../../../../..（musical/frontend/visual/calibration/u4 → 仓库根）
const REPO = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../../../../..");
// createRequire 基准用 frontend/package.json（依赖 pngjs 解析自 frontend/node_modules）
const req = createRequire(path.join(REPO, "musical/frontend/package.json"));
const { PNG } = req("pngjs");
const PNG_PATH = path.join(REPO, "designs/web/screens/S3.1-settings-servers.png");
const PANEL = [0x0e, 0x14, 0x0e];
const INSET = [0x07, 0x0a, 0x07];

function bandRuns(y0, y1, x0, x1, bg, tol, mergeGap) {
  const png = PNG.sync.read(readFileSync(PNG_PATH));
  const runs = [];
  let start = -1;
  for (let x = x0 * 2; x <= x1 * 2; x++) {
    let n = 0;
    for (let y = y0 * 2; y <= y1 * 2; y++) {
      const i = (y * png.width + x) * 4;
      const d = Math.abs(png.data[i] - bg[0]) + Math.abs(png.data[i + 1] - bg[1]) + Math.abs(png.data[i + 2] - bg[2]);
      if (d > tol) n++;
    }
    if (n > 0) {
      if (start < 0) start = x;
    } else if (start >= 0) {
      runs.push([start / 2, x / 2]);
      start = -1;
    }
  }
  if (start >= 0) runs.push([start / 2, x1]);
  const merged = [];
  for (const r of runs) {
    const last = merged[merged.length - 1];
    if (last && r[0] - last[1] < mergeGap) last[1] = r[1];
    else merged.push([...r]);
  }
  return merged;
}

console.log("== S3.1 设计稿 PNG 几何锚点（逻辑 px）==");
console.log("卡1 指标标签+值行带 y118-165:", JSON.stringify(bandRuns(118, 165, 540, 1080, PANEL, 55, 10)));
console.log("  → 列锚点（标签与值同 x）：570.5 / 677 / 745.5 / 820.5 / 900.5");
console.log("离线卡 指标行带 y276-298:", JSON.stringify(bandRuns(276, 298, 540, 1080, PANEL, 55, 10)));
console.log("  → 离线卡列锚点：570.5 / 640 / 708.5 / 783.5 / 864.5（VERSION 列宽 69.5，列组左移 37）");
console.log("卡1 右缘 baton 行带 y125-150:", JSON.stringify(bandRuns(125, 150, 1150, 1412, PANEL, 55, 10)));
console.log("  → baton ink 1252-1313；图标 ink 1332.5 / 1356.5 / 1382-1393（pitch≈25，右对齐 1392）");
console.log("离线卡 右缘 y288-316:", JSON.stringify(bandRuns(288, 316, 1150, 1412, PANEL, 55, 6)));
console.log("  → offline ink 1165.5-1312.5；图标同上（文本→图标间隙 ≈20）");
console.log("turn 行1 文本带 y386-400:", JSON.stringify(bandRuns(386, 400, 260, 1240, INSET, 55, 6)));
console.log("  → 行缘 265.5、chip 盒 275.5-316.5、标题 326.5 起（间距 10）");
console.log("名称/url（卡2）y205-240:", JSON.stringify(bandRuns(205, 222, 280, 580, PANEL, 55, 8)), JSON.stringify(bandRuns(224, 240, 280, 580, PANEL, 55, 8)));
console.log("  → name ink 290-337，url ink 290-427（行距 3）");

// U10 定标扫描：设计稿改版（顶栏统一 / 徽章居中 / 三栏头线对齐 / 右栏去重复 TURN）
// 后，受影响 PNG 的几何证据采集。物理 px 基准（导出 2x），报告逻辑 px（÷2）。
// 用法：node visual/calibration/u10/scan-geometry.mjs <仓库根>
import fs from "node:fs";
import path from "node:path";
import { PNG } from "pngjs";

const root = process.argv[2] ?? path.resolve(import.meta.dirname, "../../../..");
const screens = path.join(root, "designs/web/screens");

// terminal 皮肤关键色（design-tokens.md）
const C = {
  bgPanel: [0x0e, 0x14, 0x0e],
  bgBase: [0x0a, 0x0e, 0x0a],
  borderSubtle: [0x1d, 0x28, 0x1d],
  borderStrong: [0x2e, 0x40, 0x30],
  accent: [0x4a, 0xff, 0x8a],
  accentSoft: [0x16, 0x30, 0x1f],
  warn: [0xff, 0xb8, 0x4a],
  textPrimary: [0xd8, 0xe6, 0xd8],
  textSecondary: [0x8d, 0xa6, 0x8d],
  textDim: [0x54, 0x68, 0x4f],
};

function load(name) {
  const png = PNG.sync.read(fs.readFileSync(path.join(screens, name)));
  return png;
}

function px(png, x, y) {
  const i = (y * png.width + x) * 4;
  return [png.data[i], png.data[i + 1], png.data[i + 2]];
}

function eq(a, b, tol = 8) {
  return Math.abs(a[0] - b[0]) <= tol && Math.abs(a[1] - b[1]) <= tol && Math.abs(a[2] - b[2]) <= tol;
}

/** 区域内「某行 = 分隔线」检测：单一颜色覆盖率超过阈值的最长行。 */
function dividerRows(png, x0, x1, y0, y1, color, coverage = 0.85) {
  const hits = [];
  for (let y = y0; y < y1; y++) {
    let count = 0;
    for (let x = x0; x < x1; x++) {
      if (eq(px(png, x, y), color)) count++;
    }
    if (count / (x1 - x0) >= coverage) hits.push(y);
  }
  return hits;
}

/** 区域内非背景色像素的包围盒（背景 = 传入基准色，容差内都算背景）。 */
function inkBBox(png, x0, x1, y0, y1, bg, tol = 12) {
  let minX = Infinity, minY = Infinity, maxX = -1, maxY = -1;
  for (let y = y0; y < y1; y++) {
    for (let x = x0; x < x1; x++) {
      if (!eq(px(png, x, y), bg, tol)) {
        if (x < minX) minX = x;
        if (x > maxX) maxX = x;
        if (y < minY) minY = y;
        if (y > maxY) maxY = y;
      }
    }
  }
  return minX === Infinity ? null : { minX, minY, maxX, maxY };
}

/** 区域内指定颜色的行覆盖范围（如上划线的 y 区间）。 */
function colorRows(png, x0, x1, y0, y1, color, minCount = 4) {
  const rows = [];
  for (let y = y0; y < y1; y++) {
    let count = 0;
    for (let x = x0; x < x1; x++) {
      if (eq(px(png, x, y), color)) count++;
    }
    if (count >= minCount) rows.push({ y, count });
  }
  return rows;
}

const L = (v) => Math.round((v / 2) * 10) / 10; // 物理→逻辑
const box = (b) => (b ? `x ${L(b.minX)}..${L(b.maxX)}  y ${L(b.minY)}..${L(b.maxY)}  (w ${L(b.maxX - b.minX + 1)}, h ${L(b.maxY - b.minY + 1)})` : "none");

// ---------- S2 基准 ----------
{
  const png = load("S2-console-waiting-human.png");
  console.log("== S2 ==");
  // 三栏分隔线（各栏区域分别扫描，y 90..130 逻辑 → 180..260 物理）
  const side = dividerRows(png, 4, 524, 80, 140, C.borderSubtle);
  const sess = dividerRows(png, 532, 2288, 80, 140, C.borderSubtle);
  const insp = dividerRows(png, 2292, 2876, 80, 140, C.borderSubtle);
  console.log("侧栏头线 rows:", side.map(L).join(","));
  console.log("会话头线 rows:", sess.map(L).join(","));
  console.log("面板页签行线 rows:", insp.map(L).join(","));
  // 顶栏：Logo 组墨迹（左区；限制在顶栏内 y<48 逻辑）
  const logo = inkBBox(png, 0, 500, 0, 94, C.bgPanel);
  console.log("顶栏 Logo 墨迹:", box(logo));
  // 徽章：accent-soft 底盒（容差收紧，避开 border-subtle 串色；右区，x>1100 逻辑）
  const badgeRows = colorRows(png, 2200, 2700, 0, 94, C.accentSoft, 40);
  if (badgeRows.length) {
    console.log("徽章 accent-soft rows:", L(badgeRows[0].y), "..", L(badgeRows[badgeRows.length - 1].y), "maxW=", L(Math.max(...badgeRows.map(r => r.count))));
  }
  // 图标行（右缘三个图标）
  const iconInk = inkBBox(png, 2680, 2880, 0, 94, C.bgPanel);
  console.log("图标组墨迹:", box(iconInk));
  // 徽章文字（accent 色墨）行范围
  const badgeText = colorRows(png, 2200, 2700, 0, 94, C.accent, 6);
  if (badgeText.length) console.log("徽章 accent 墨 rows:", L(badgeText[0].y), "..", L(badgeText[badgeText.length - 1].y));
}

// ---------- S2.4 空白 draft（右栏定标页） ----------
{
  const png = load("S2.4-console-draft.png");
  console.log("== S2.4 ==");
  const underline = colorRows(png, 2292, 2600, 170, 200, C.accent, 8);
  if (underline.length) console.log("TURN 页签下划线 rows:", L(underline[0].y), "..", L(underline[underline.length - 1].y), "maxW=", L(Math.max(...underline.map(r => r.count))));
  const tabText = colorRows(png, 2292, 2600, 110, 160, C.textPrimary, 3);
  const tabTextDim = colorRows(png, 2292, 2600, 110, 160, C.textDim, 3);
  if (tabText.length) console.log("页签 active 墨 rows:", L(tabText[0].y), "..", L(tabText[tabText.length - 1].y));
  if (tabTextDim.length) console.log("页签 inactive 墨 rows:", L(tabTextDim[0].y), "..", L(tabTextDim[tabTextDim.length - 1].y));
  // DRAFT 状态芯片盒（内容区首个元素；分隔线在 50 逻辑 → 芯片盒从 ~62 开始）
  const chipBox = inkBBox(png, 2292, 2600, 110, 180, C.bgBase);
  console.log("DRAFT 芯片盒墨迹:", box(chipBox));
}

// ---------- S2.5 折叠态 ----------
{
  const png = load("S2.5-console-collapsed.png");
  console.log("== S2.5 ==");
  const rail = dividerRows(png, 4, 100, 60, 130, C.borderSubtle);
  const sess = dividerRows(png, 112, 2288, 60, 130, C.borderSubtle);
  const insp = dividerRows(png, 2292, 2876, 60, 130, C.borderSubtle);
  console.log("窄栏头线 rows:", rail.map(L).join(","));
  console.log("会话头线 rows:", sess.map(L).join(","));
  console.log("面板边条线 rows:", insp.map(L).join(","));
}

// ---------- S3 设置中心（顶栏右缘 / Logo 组对照） ----------
{
  const png = load("S3-settings.png");
  console.log("== S3 ==");
  const logo = inkBBox(png, 0, 800, 0, 100, C.bgPanel);
  console.log("顶栏 Logo 墨迹:", box(logo));
  const xInk = inkBBox(png, 2780, 2880, 0, 100, C.bgPanel);
  console.log("× 按钮墨迹:", box(xInk));
  const crumb = inkBBox(png, 480, 900, 0, 100, C.bgPanel);
  console.log("面包屑区墨迹:", box(crumb));
}

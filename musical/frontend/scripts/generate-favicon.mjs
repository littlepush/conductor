// 生成标签页图标：favicon.ico（16 / 32 / 48 三档 PNG）与 favicon-180.png。
//
// 用法（在 musical/frontend/ 下）：npm run favicon
//
// 规范来源：
// - designs/web/components.md「C / Favicon」一节：图形取 Logo Mark 组件原生盒子等比缩放
//   填满目标画布，16px 档用 LogoMark17，32 / 48 与 180 用 LogoMark40；
//   颜色固定用默认皮肤 terminal 的 accent（#4AFF8A）与 bg-base（#0A0E0A）。
// - designs/web/design-tokens.md 圆角一节：radius-icon = 边长的 22.5%，
//   仅 favicon 这类静态图标按边长百分比取圆角。
//
// 生成方式：组件是 React 组件（颜色走 currentColor），先用 vite 的 ssrLoadModule
// 把组件渲染成 HTML 字符串，再用 Playwright（Chromium）无头浏览器按 8 倍尺寸截图，
// 最后在浏览器里用 canvas 高质量缩到目标尺寸，铺到圆角方块背景上。
//
// 自检：生成完会解包每一档，量出绿色图形的包围盒，和「组件原生包围盒 × 缩放比」
// 对比，任一边偏差超过 1.5px 就报错退出——保证重新生成的图标和组件本身等比一致。
// Logo 组件变更后重跑本脚本即可，无需手工干预。

import { writeFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

import { chromium } from "playwright";
import { PNG } from "pngjs";
import { createServer } from "vite";

// terminal 皮肤（默认皮肤）的 accent 与 bg-base，取值以 designs/web/design-tokens.md 为准
const ACCENT = "#4AFF8A";
const BG = "#0A0E0A";
// radius-icon：圆角半径 = 边长 × 22.5%（design-tokens.md 圆角一节）
const RADIUS_RATIO = 0.225;
// 截图放大倍数：先按 8 倍尺寸渲染再缩小，小尺寸图形的抗锯齿更干净
const DSF = 8;
// 包围盒自检容差（px）：换算到目标画布后边线最多差这么多
const BBOX_TOLERANCE = 1.5;

const FRONTEND_DIR = path.dirname(path.dirname(fileURLToPath(import.meta.url)));
const PUBLIC_DIR = path.join(FRONTEND_DIR, "public");

// ICO 三档：画布尺寸 → 用哪个组件（组件盒子原生边长）
const ICO_ENTRIES = [
  { size: 16, mark: "17" },
  { size: 32, mark: "40" },
  { size: 48, mark: "40" },
];
// 苹果收藏 / 现代浏览器用的单图：满幅不透明方块，系统自己裁圆角
const PNG180_SIZE = 180;

/** 量 PNG 里绿色图形（accent 色）的包围盒。返回像素坐标，没有绿色时抛错。 */
function greenBBox(png) {
  let minX = Infinity;
  let minY = Infinity;
  let maxX = -Infinity;
  let maxY = -Infinity;
  let count = 0;
  for (let y = 0; y < png.height; y++) {
    for (let x = 0; x < png.width; x++) {
      const i = (y * png.width + x) * 4;
      const r = png.data[i];
      const g = png.data[i + 1];
      const b = png.data[i + 2];
      const a = png.data[i + 3];
      if (a > 8 && g - Math.max(r, b) > 30) {
        count++;
        if (x < minX) minX = x;
        if (x > maxX) maxX = x;
        if (y < minY) minY = y;
        if (y > maxY) maxY = y;
      }
    }
  }
  if (count === 0) {
    throw new Error("渲染结果里没有绿色图形，组件渲染失败");
  }
  return { minX, minY, maxX, maxY };
}

/** 把组件 HTML 放进 size×size 的裁切盒里渲染截图，返回 PNG 字节。scale = 画布 / 组件盒。 */
async function shootMark(page, markup, native, size) {
  const scale = size / native;
  const html = `<!doctype html><html><head><meta charset="utf-8" />
<style>html,body{margin:0;padding:0;background:transparent;}</style></head><body>
<div id="shot" style="position:relative;width:${size}px;height:${size}px;overflow:hidden;background:transparent;">
<div style="position:absolute;left:0;top:0;width:${native}px;height:${native}px;transform:scale(${scale});transform-origin:0 0;color:${ACCENT};">${markup}</div>
</div></body></html>`;
  await page.setContent(html);
  await page.evaluate(
    () =>
      new Promise((resolve) =>
        requestAnimationFrame(() => requestAnimationFrame(resolve)),
      ),
  );
  const shot = await page.locator("#shot").screenshot({ omitBackground: true });
  return shot;
}

/** 在浏览器里把截图高质量缩到 size×size，铺到背景上，返回最终 PNG 字节。 */
async function finish(page, shotDataUrl, size, rounded) {
  const dataUrl = await page.evaluate(
    async ({ src, side, bg, ratio, doRound }) => {
      const img = new Image();
      img.src = src;
      await img.decode();
      // 先缩到目标尺寸（高质量插值），小图形的边缘更平滑
      const graphic = document.createElement("canvas");
      graphic.width = side;
      graphic.height = side;
      const g = graphic.getContext("2d");
      g.imageSmoothingEnabled = true;
      g.imageSmoothingQuality = "high";
      g.drawImage(img, 0, 0, side, side);
      // 再铺到背景上：ICO 三档圆角外透明，180 满幅不透明
      const out = document.createElement("canvas");
      out.width = side;
      out.height = side;
      const c = out.getContext("2d");
      c.beginPath();
      if (doRound) {
        c.roundRect(0, 0, side, side, side * ratio);
      } else {
        c.rect(0, 0, side, side);
      }
      c.fillStyle = bg;
      c.fill();
      c.drawImage(graphic, 0, 0);
      return out.toDataURL("image/png");
    },
    { src: shotDataUrl, side: size, bg: BG, ratio: RADIUS_RATIO, doRound: rounded },
  );
  return Buffer.from(dataUrl.split(",")[1], "base64");
}

/** 组装 ICO 文件：目录头 + 每条 16 字节目录项 + PNG 数据。 */
function buildIco(entries) {
  const header = Buffer.alloc(6);
  header.writeUInt16LE(0, 0);
  header.writeUInt16LE(1, 2); // 类型 1 = 图标
  header.writeUInt16LE(entries.length, 4);
  const dir = Buffer.alloc(16 * entries.length);
  const parts = [header, dir];
  let offset = 6 + dir.length;
  entries.forEach((entry, i) => {
    const e = dir.subarray(i * 16, (i + 1) * 16);
    e.writeUInt8(entry.size, 0);
    e.writeUInt8(entry.size, 1);
    e.writeUInt8(0, 2); // 调色板颜色数，PNG 不用
    e.writeUInt8(0, 3);
    e.writeUInt16LE(1, 4); // 颜色平面数
    e.writeUInt16LE(32, 6); // 每像素位数，PNG 固定写 32
    e.writeUInt32LE(entry.data.length, 8);
    e.writeUInt32LE(offset, 12);
    offset += entry.data.length;
    parts.push(entry.data);
  });
  return Buffer.concat(parts);
}

async function main() {
  // 1. 组件 → HTML 字符串（React 服务端渲染，不需要起前端服务）
  const server = await createServer({
    configFile: false,
    root: FRONTEND_DIR,
    logLevel: "silent",
  });
  const { renderToStaticMarkup } = await import("react-dom/server");
  const mod17 = await server.ssrLoadModule("/src/components/logo/LogoMark17.tsx");
  const mod40 = await server.ssrLoadModule("/src/components/logo/LogoMark40.tsx");
  const markups = {
    17: renderToStaticMarkup(mod17.LogoMark17({})),
    40: renderToStaticMarkup(mod40.LogoMark40({})),
  };
  await server.close();

  const browser = await chromium.launch();
  const page = await browser.newPage({
    viewport: { width: 400, height: 400 },
    deviceScaleFactor: DSF,
  });

  // 2. 量两个组件原生盒子里绿色图形的包围盒（CSS 像素），作为等比自检的基准
  const native = {};
  for (const [mark, markup] of Object.entries(markups)) {
    const side = Number(mark);
    const shot = await shootMark(page, markup, side, side);
    const box = greenBBox(PNG.sync.read(shot));
    native[mark] = {
      minX: box.minX / DSF,
      minY: box.minY / DSF,
      maxX: box.maxX / DSF,
      maxY: box.maxY / DSF,
    };
  }

  // 3. 逐档渲染 + 自检：最终图形的包围盒必须和原生包围盒等比
  const icoParts = [];
  for (const { size, mark } of ICO_ENTRIES) {
    const side = Number(mark);
    const scale = size / side;
    const shot = await shootMark(page, markups[mark], side, size);
    const png = await finish(page, `data:image/png;base64,${shot.toString("base64")}`, size, true);
    const box = greenBBox(PNG.sync.read(png));
    const expected = {
      minX: native[mark].minX * scale,
      minY: native[mark].minY * scale,
      maxX: native[mark].maxX * scale,
      maxY: native[mark].maxY * scale,
    };
    const drift = Math.max(
      Math.abs(box.minX - expected.minX),
      Math.abs(box.minY - expected.minY),
      Math.abs(box.maxX - expected.maxX),
      Math.abs(box.maxY - expected.maxY),
    );
    console.log(
      `${size}px 档：图形包围盒 x ${box.minX}-${box.maxX}，y ${box.minY}-${box.maxY}` +
        `（等比预期 x ${expected.minX.toFixed(1)}-${expected.maxX.toFixed(1)}，` +
        `y ${expected.minY.toFixed(1)}-${expected.maxY.toFixed(1)}）`,
    );
    if (drift > BBOX_TOLERANCE) {
      throw new Error(`${size}px 档图形包围盒和组件原生位置偏差 ${drift.toFixed(1)}px，超过容差`);
    }
    icoParts.push({ size, data: png });
  }

  // 4. 180 满幅不透明方块（系统自己裁圆角，所以不做圆角透明）
  const shot180 = await shootMark(page, markups["40"], 40, PNG180_SIZE);
  const png180 = await finish(
    page,
    `data:image/png;base64,${shot180.toString("base64")}`,
    PNG180_SIZE,
    false,
  );

  await browser.close();

  // 5. 写文件
  const icoPath = path.join(PUBLIC_DIR, "favicon.ico");
  const pngPath = path.join(PUBLIC_DIR, "favicon-180.png");
  writeFileSync(icoPath, buildIco(icoParts));
  writeFileSync(pngPath, png180);
  console.log(`已生成 ${icoPath}（16/32/48 三档）与 ${pngPath}`);
}

main().catch((err) => {
  console.error(err);
  process.exit(1);
});

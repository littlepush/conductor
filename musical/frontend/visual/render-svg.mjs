// 把 Penpot 导出的 SVG 定稿图按 2 倍清晰度栅格化为 PNG（走查批 G 基线重制专用工具）。
// 背景：Penpot MCP 插件的 PNG 导出只有 1 倍清晰度，而 visual/run.mjs 对基准图做
// 尺寸强校验（截图 2x = 2880×1800，基准必须同尺寸）。SVG 是矢量的，用本脚本
// 以 deviceScaleFactor=2 渲染即得 2x PNG，文字用 @fontsource 的 woff2 注入，
// 与前端截图的字体来源一致。
//
// 用法：node render-svg.mjs <svg 目录> <png 输出目录>
// 前置：musical/frontend 下 npm i 已装 playwright 与 @fontsource。

import { chromium } from "playwright";
import { readFileSync, readdirSync, writeFileSync, mkdirSync } from "node:fs";
import path from "node:path";

const svgDir = process.argv[2];
const outDir = process.argv[3];
if (!svgDir || !outDir) {
  console.error("用法: node render-svg.mjs <svg 目录> <png 输出目录>");
  process.exit(1);
}
mkdirSync(outDir, { recursive: true });

const FRONTEND = path.resolve(new URL(import.meta.url).pathname, "../../../..");
const fontDir = path.join(FRONTEND, "node_modules/@fontsource");
const fontFace = (family, file, weight) =>
  `@font-face { font-family: '${family}'; font-style: normal; font-weight: ${weight}; ` +
  `src: url('file://${fontDir}/${file}') format('woff2'); }`;

const fontCss = [
  fontFace("JetBrains Mono", "jetbrains-mono/files/jetbrains-mono-latin-400-normal.woff2", 400),
  fontFace("JetBrains Mono", "jetbrains-mono/files/jetbrains-mono-latin-700-normal.woff2", 700),
  fontFace("Inter", "inter/files/inter-latin-400-normal.woff2", 400),
  fontFace("Inter", "inter/files/inter-latin-600-normal.woff2", 600),
  fontFace("Inter", "inter/files/inter-latin-700-normal.woff2", 700),
].join("\n");

const files = readdirSync(svgDir).filter((f) => f.endsWith(".svg"));
if (files.length === 0) {
  console.error("svg 目录为空:", svgDir);
  process.exit(1);
}

const browser = await chromium.launch();
const page = await browser.newPage({ viewport: { width: 1500, height: 1000 }, deviceScaleFactor: 2 });
let ok = 0;
for (const file of files) {
  const raw = readFileSync(path.join(svgDir, file), "utf8");
  const widthMatch = /width="([\d.]+)px"/.exec(raw);
  const heightMatch = /height="([\d.]+)px"/.exec(raw);
  const w = Math.ceil(Number(widthMatch?.[1] ?? 1440));
  const h = Math.ceil(Number(heightMatch?.[1] ?? 900));
  const html =
    `<!doctype html><html><head><style>${fontCss}` +
    `html,body{margin:0;padding:0;background:#0a0e0a;}svg{display:block;}</style></head>` +
    `<body>${raw}</body></html>`;
  await page.setViewportSize({ width: w, height: h });
  await page.setContent(html, { waitUntil: "load" });
  await page.evaluate(async () => {
    await document.fonts.ready;
    await new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)));
  });
  const out = path.join(outDir, file.replace(/\.svg$/, ".png"));
  const buffer = await page.screenshot({ clip: { x: 0, y: 0, width: w, height: h } });
  writeFileSync(out, buffer);
  ok += 1;
  console.log(`OK ${file} ${w}x${h} -> ${(w * 2)}x${(h * 2)}`);
}
await browser.close();
console.log(`完成 ${ok}/${files.length}`);

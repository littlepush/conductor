// Rasterize approved Penpot SVG exports as 2x PNG references. Penpot's PNG
// export is 1x, while visual/run.mjs requires the 2x screenshot dimensions.
// Rendering the vector source with deviceScaleFactor=2 produces the required
// size. Injected @fontsource files match the fonts used by the frontend.
//
// Usage: node render-svg.mjs <svg-directory> <png-output-directory>
// Run npm install in musical/frontend first to provide Playwright and fonts.

import { chromium } from "playwright";
import { readFileSync, readdirSync, writeFileSync, mkdirSync } from "node:fs";
import path from "node:path";

const svgDir = process.argv[2];
const outDir = process.argv[3];
if (!svgDir || !outDir) {
  console.error("Usage: node render-svg.mjs <svg-directory> <png-output-directory>");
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
  console.error("The SVG directory is empty:", svgDir);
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
console.log(`Completed ${ok}/${files.length}`);

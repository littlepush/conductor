// Generate favicon.ico with 16, 32, and 48 px PNG entries, plus favicon-180.png.
//
// Run `npm run favicon` from musical/frontend.
//
// Design sources:
// - The `C / Favicon` section in designs/web/components.md scales a Logo Mark
//   from its native box to fill the target canvas. The 16 px entry uses
//   LogoMark17; the 32, 48, and 180 px images use LogoMark40. Colors are the
//   terminal skin's accent (#4AFF8A) and bg-base (#0A0E0A).
// - The radius section in designs/web/design-tokens.md defines radius-icon as
//   22.5% of the side length for static icons such as favicons.
//
// Render the React components to HTML through Vite, capture them in Chromium at
// 8x resolution, then downsample them on a canvas and add the icon background.
//
// The script measures each generated accent-colored bounding box against the
// scaled native component box. A drift above 1.5 px fails the build.

import { writeFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

import { chromium } from "playwright";
import { PNG } from "pngjs";
import { createServer } from "vite";

// Terminal skin colors from designs/web/design-tokens.md.
const ACCENT = "#4AFF8A";
const BG = "#0A0E0A";
// radius-icon is 22.5% of the side length.
const RADIUS_RATIO = 0.225;
// Capture at 8x before downsampling for cleaner small-icon antialiasing.
const DSF = 8;
// Maximum allowed bounding-box drift on the target canvas, in pixels.
const BBOX_TOLERANCE = 1.5;

const FRONTEND_DIR = path.dirname(path.dirname(fileURLToPath(import.meta.url)));
const PUBLIC_DIR = path.join(FRONTEND_DIR, "public");

// Map each ICO canvas size to the matching native component box.
const ICO_ENTRIES = [
  { size: 16, mark: "17" },
  { size: 32, mark: "40" },
  { size: 48, mark: "40" },
];
// Apple and modern browsers crop the opaque 180 px image themselves.
const PNG180_SIZE = 180;

/** Return the accent-colored pixel bounds, or throw if no accent pixels exist. */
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
    throw new Error("The rendered component does not contain the accent graphic");
  }
  return { minX, minY, maxX, maxY };
}

/** Render component HTML in a square crop and return PNG bytes. */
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

/** Downsample the capture, add its background, and return final PNG bytes. */
async function finish(page, shotDataUrl, size, rounded) {
  const dataUrl = await page.evaluate(
    async ({ src, side, bg, ratio, doRound }) => {
      const img = new Image();
      img.src = src;
      await img.decode();
      // Downsample with high-quality interpolation for smoother small edges.
      const graphic = document.createElement("canvas");
      graphic.width = side;
      graphic.height = side;
      const g = graphic.getContext("2d");
      g.imageSmoothingEnabled = true;
      g.imageSmoothingQuality = "high";
      g.drawImage(img, 0, 0, side, side);
      // ICO entries are transparent outside the rounded background; 180 is opaque.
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

/** Build an ICO header, 16-byte directory entries, and PNG payloads. */
function buildIco(entries) {
  const header = Buffer.alloc(6);
  header.writeUInt16LE(0, 0);
  header.writeUInt16LE(1, 2); // Type 1 is an icon.
  header.writeUInt16LE(entries.length, 4);
  const dir = Buffer.alloc(16 * entries.length);
  const parts = [header, dir];
  let offset = 6 + dir.length;
  entries.forEach((entry, i) => {
    const e = dir.subarray(i * 16, (i + 1) * 16);
    e.writeUInt8(entry.size, 0);
    e.writeUInt8(entry.size, 1);
    e.writeUInt8(0, 2); // PNG entries do not use a palette count.
    e.writeUInt8(0, 3);
    e.writeUInt16LE(1, 4); // Color planes.
    e.writeUInt16LE(32, 6); // PNG entries use 32 bits per pixel.
    e.writeUInt32LE(entry.data.length, 8);
    e.writeUInt32LE(offset, 12);
    offset += entry.data.length;
    parts.push(entry.data);
  });
  return Buffer.concat(parts);
}

async function main() {
  // 1. Render the components to HTML without starting the frontend service.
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

  // 2. Measure both native component boxes in CSS pixels.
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

  // 3. Render each size and compare its bounds with the scaled native box.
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
      `${size}px: graphic bounds x ${box.minX}-${box.maxX}, y ${box.minY}-${box.maxY}` +
        ` (expected x ${expected.minX.toFixed(1)}-${expected.maxX.toFixed(1)}, ` +
        `y ${expected.minY.toFixed(1)}-${expected.maxY.toFixed(1)})`,
    );
    if (drift > BBOX_TOLERANCE) {
      throw new Error(`${size}px graphic bounds drifted ${drift.toFixed(1)}px from the native component, above the tolerance`);
    }
    icoParts.push({ size, data: png });
  }

  // 4. Generate the opaque 180 px image; the platform applies its own crop.
  const shot180 = await shootMark(page, markups["40"], 40, PNG180_SIZE);
  const png180 = await finish(
    page,
    `data:image/png;base64,${shot180.toString("base64")}`,
    PNG180_SIZE,
    false,
  );

  await browser.close();

  // 5. Write the generated files.
  const icoPath = path.join(PUBLIC_DIR, "favicon.ico");
  const pngPath = path.join(PUBLIC_DIR, "favicon-180.png");
  writeFileSync(icoPath, buildIco(icoParts));
  writeFileSync(pngPath, png180);
  console.log(`Generated ${icoPath} (16/32/48 px) and ${pngPath}`);
}

main().catch((err) => {
  console.error(err);
  process.exit(1);
});

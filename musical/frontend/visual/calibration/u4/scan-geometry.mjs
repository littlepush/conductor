





import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import path from "node:path";
import { fileURLToPath } from "node:url";


const REPO = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../../../../..");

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

console.log("== S3.1 design PNG geometry anchors (logical px) ==");
console.log("card 1 metric labels and values, y118-165:", JSON.stringify(bandRuns(118, 165, 540, 1080, PANEL, 55, 10)));
console.log("  → column anchors shared by labels and values: 570.5 / 677 / 745.5 / 820.5 / 900.5");
console.log("offline card metric band, y276-298:", JSON.stringify(bandRuns(276, 298, 540, 1080, PANEL, 55, 10)));
console.log("  → offline-card column anchors: 570.5 / 640 / 708.5 / 783.5 / 864.5 (VERSION width 69.5; group shifted left 37)");
console.log("card 1 right-edge baton band, y125-150:", JSON.stringify(bandRuns(125, 150, 1150, 1412, PANEL, 55, 10)));
console.log("  → baton ink 1252-1313; icon ink 1332.5 / 1356.5 / 1382-1393 (pitch≈25; right edge 1392)");
console.log("offline card right edge, y288-316:", JSON.stringify(bandRuns(288, 316, 1150, 1412, PANEL, 55, 6)));
console.log("  → offline ink 1165.5-1312.5; same icon positions, with about 20px from text to icons");
console.log("turn row 1 text band, y386-400:", JSON.stringify(bandRuns(386, 400, 260, 1240, INSET, 55, 6)));
console.log("  → row edge 265.5, chip box 275.5-316.5, title begins at 326.5 (10px gap)");
console.log("name and URL on card 2, y205-240:", JSON.stringify(bandRuns(205, 222, 280, 580, PANEL, 55, 8)), JSON.stringify(bandRuns(224, 240, 280, 580, PANEL, 55, 8)));
console.log("  → name ink 290-337, URL ink 290-427 (3px line gap)");

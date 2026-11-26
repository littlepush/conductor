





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

console.log("== S3.1 design PNG dawn harbor leaf ocean ( logic px)==");
console.log("card1 plum moss sky leaf+blue glade oak coral y118-165:", JSON.stringify(bandRuns(118, 165, 540, 1080, PANEL, 55, 10)));
console.log("  → cedar orchid olive plum ( rain meadow plum vale and spring hill sage meadow x):570.5 / 677 / 745.5 / 820.5 / 900.5");
console.log("pine rain moss pine rain maple ridge flint y276-298:", JSON.stringify(bandRuns(276, 298, 540, 1080, PANEL, 55, 10)));
console.log("  → mist ridge moon linden:570.5 / 640 / 708.5 / 783.5 / 864.5(VERSION jade field mist wind 69.5, wood maple wind dune 37)");
console.log("card1 right edge baton brook forest marsh linden y125-150:", JSON.stringify(bandRuns(125, 150, 1150, 1412, PANEL, 55, 10)));
console.log("  → baton ink 1252-1313; cloud shore glade bay ink 1332.5 / 1356.5 / 1382-1393(pitch≈25, leaf flint thorn ash 1392)");
console.log("pine rain moss pine right edge y288-316:", JSON.stringify(bandRuns(288, 316, 1150, 1412, PANEL, 55, 6)));
console.log("  → offline ink 1165.5-1312.5; shore vale river forest ( text→orchid vale cliff dune ≈20)");
console.log("turn dune moon ridge sun1 text with y386-400:", JSON.stringify(bandRuns(386, 400, 260, 1240, INSET, 55, 6)));
console.log("  → shore ridge maple vale 265.5,chip box 275.5-316.5, title 326.5 start ( bay blue sky rose 10)");
console.log("cliff wind maple river/url( card2)y205-240:", JSON.stringify(bandRuns(205, 222, 280, 580, PANEL, 55, 8)), JSON.stringify(bandRuns(224, 240, 280, 580, PANEL, 55, 8)));
console.log("  → name ink 290-337,url ink 290-427( gold gold ridge gold 3)");

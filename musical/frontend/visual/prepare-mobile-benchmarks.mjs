// mobile 基准图预处理：designs/mobile/screens/ 的定稿图带 iOS 系统区
//（顶部状态栏 44 + 底部 home indicator 34 与画板注释带，M0.1 适配规范），web 实现不渲染
// 系统 UI，像素对比前统一裁掉这两段，输出到 visual/mobile-benchmarks/。
// 裁剪版是派生物（不入库的生成物也可以重跑本脚本再生）；定稿图仍以
// Penpot 导出的 designs/mobile/screens/ 为唯一源——改稿后重导出再重跑本脚本。
//
// 用法：node visual/prepare-mobile-benchmarks.mjs
// 输出尺寸：390×844 画板 → 390×766；两张规范图（M0 / M0.1，1560 宽）不裁。

import { mkdirSync, readdirSync, readFileSync, writeFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { PNG } from "pngjs";

const VISUAL_DIR = path.dirname(fileURLToPath(import.meta.url));
const FRONTEND_DIR = path.dirname(VISUAL_DIR);
const REPO_ROOT = path.resolve(FRONTEND_DIR, "../..");
const SRC_DIR = path.join(REPO_ROOT, "designs/mobile/screens");
const OUT_DIR = path.join(VISUAL_DIR, "mobile-benchmarks");

export const MOBILE_STATUS_BAR = 44;
export const MOBILE_BOTTOM_TRIM = 60;

mkdirSync(OUT_DIR, { recursive: true });
let count = 0;
for (const file of readdirSync(SRC_DIR)) {
  if (!file.endsWith(".png") || !/^M\d/.test(file)) {
    continue;
  }
  const png = PNG.sync.read(readFileSync(path.join(SRC_DIR, file)));
  if (png.width !== 390 || png.height !== 844) {
    // 规范图等非手机帧画板不裁
    continue;
  }
  const cropped = new PNG({ width: 390, height: 844 - MOBILE_STATUS_BAR - MOBILE_BOTTOM_TRIM });
  PNG.bitblt(png, cropped, 0, MOBILE_STATUS_BAR, 390, cropped.height, 0, 0);
  writeFileSync(path.join(OUT_DIR, file), PNG.sync.write(cropped));
  count += 1;
}
console.log(`mobile 基准图裁剪完成：${count} 张 → ${path.relative(REPO_ROOT, OUT_DIR)}`);

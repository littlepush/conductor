// postbuild：vite build 清空输出目录后，恢复 Python 包文件 __init__.py。
//
// 为什么需要这个脚本：
// - 构建输出目录（../src/conductor/musical）同时是 Python 包目录，
//   vite build 每次都清空它（vite.config.ts 里显式 emptyOutDir: true），
//   会把 __init__.py 一起删掉；
// - 这里从 frontend/src/python-template/__init__.py 模板把 __init__.py
//   拷回去，保证「npm run build 连续跑任意次」结果一致（幂等）。
//
// 用法：npm run build 自动调用，不需要手动执行。

import { copyFileSync, existsSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const frontendRoot = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const templatePath = resolve(frontendRoot, "src/python-template/__init__.py");
const targetPath = resolve(frontendRoot, "../src/conductor/musical/__init__.py");

if (!existsSync(templatePath)) {
  console.error(`postbuild: 模板文件不存在：${templatePath}`);
  process.exit(1);
}

copyFileSync(templatePath, targetPath);
console.log(`postbuild: 已从模板恢复 ${targetPath}`);

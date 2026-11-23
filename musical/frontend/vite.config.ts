import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

// Vite 配置：musical 前端工程
//
// 关键约定（改动前先看 musical/README.md 与方案文档）：
// - base 为相对路径 './'：产物内的 js / css / favicon 引用按页面所在目录解析，
//   同一份产物既在 podium 的 /web/ 装载，也在 conductor 的 /p/{service_id}/web/
//   代理前缀下装载（work item 288，设计文档 §8；conductor 把 /p/{id}/web
//   无尾斜杠形态重定向到 /p/{id}/web/，保证相对路径解析目录一致）；
// - 构建输出到 ../src/conductor/musical（musical Python 包目录，提交进 git）；
// - outDir 在 project root 之外时 Vite 默认不清空、只打警告，
//   必须显式 emptyOutDir: true：一是每次构建清掉旧哈希文件避免无限堆积，
//   二是「清空后由 scripts/postbuild.mjs 恢复 __init__.py」的流程才能成立；
// - 开发代理：/api 与 /ws 转发到本机 podium（默认 127.0.0.1:4099），
//   开发期前后端同源，不需要 podium 的 --cors-origin。
// - vitest（方案 §4.2）：jsdom 环境，只跑 src/ 下的 *.test.*。
export default defineConfig({
  base: "./",
  plugins: [react()],
  build: {
    outDir: "../src/conductor/musical",
    emptyOutDir: true,
  },
  server: {
    port: 5173,
    proxy: {
      "/api": {
        target: "http://127.0.0.1:4099",
        changeOrigin: true,
      },
      "/ws": {
        target: "ws://127.0.0.1:4099",
        ws: true,
      },
    },
  },
  test: {
    environment: "jsdom",
    include: ["src/**/*.test.{ts,tsx}"],
    setupFiles: ["./src/test-setup.ts"],
  },
});

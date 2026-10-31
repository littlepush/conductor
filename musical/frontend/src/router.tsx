import { createHashRouter, Navigate } from "react-router";

import { AppShell } from "./app/AppShell";
import { SettingsShell } from "./features/settings/SettingsShell";
import { SessionConsolePage } from "./pages/SessionConsolePage";
import { AppearancePage } from "./pages/settings/AppearancePage";
import { ServersPage } from "./pages/settings/ServersPage";
import { TemplatesPage } from "./pages/settings/TemplatesPage";
import { TemplateCanvasPage } from "./pages/settings/TemplateCanvasPage";
import { ProvidersPage } from "./pages/settings/ProvidersPage";
import { StoragePage } from "./pages/settings/StoragePage";
import { StatisticsPage } from "./pages/settings/StatisticsPage";
import { AboutPage } from "./pages/settings/AboutPage";

// hash 路由表：界面内部全部用 #/ 路径（不会发给服务器，
// 所以 podium 侧不需要任何单页应用路径回退）。
// 每个 session、每个设置页都有独立 URL，可以直接打开。
// S3 设置系列挂在 SettingsShell（左导航常驻 + 顶栏面包屑）下；
// S2 执行台（AppShell）在 U5 立骨架，当前仍是占位。
export const router = createHashRouter([
  {
    path: "/",
    element: <AppShell />,
    children: [
      // S2 执行台（AppShell）：index（空白草稿）+ 通配（会话页等）挂同一个
      // SessionConsolePage 元素。同组件同位置，React 复用实例——控制台内部
      // 导航（会话 ↔ 草稿、会话 ↔ 会话）不卸载组件，内容区多实例常驻、
      // 切换只是显隐（Issue #24）。
      // 控制台以外的路径（/settings 系列、DEV 的 /_dev/*）是平级分支，
      // 精确路径优先级高于 *，不受影响。
      { index: true, element: <SessionConsolePage /> },
      { path: "*", element: <SessionConsolePage /> },
    ],
  },
  {
    // S3 设置中心外壳：左导航全系列常驻，顶栏 Logo / 面包屑 / × 回 S2
    path: "/settings",
    element: <SettingsShell />,
    children: [
      // #/settings 没有独立页面：替换当前历史记录跳转到第一个子页外观，
      // 浏览器后退不会多出一步。将来 settings 有了独立首页，
      // 去掉这个重定向、挂上自己的页面即可。
      { index: true, element: <Navigate to="/settings/appearance" replace /> },
      { path: "appearance", element: <AppearancePage /> },
      { path: "servers", element: <ServersPage /> },
      { path: "templates", element: <TemplatesPage /> },
      { path: "templates/:name", element: <TemplateCanvasPage /> },
      { path: "providers", element: <ProvidersPage /> },
      { path: "storage", element: <StoragePage /> },
      // 走查批 G18：服务器侧统计自 STORAGE 拆出，独立 STATISTICS 页
      { path: "statistics", element: <StatisticsPage /> },
      { path: "about", element: <AboutPage /> },
    ],
  },
  // 开发专用路由：控件预览、组件截图、定标静态壳。
  // 与 AppShell 平级注册，不套占位外壳，截图即整页。
  // 仅 DEV 构建注册：import.meta.env.DEV 在产物里是常量 false，
  // 整段路由连同懒加载的 dev 模块一起被构建裁掉，不进生产产物。
  ...(import.meta.env.DEV
    ? [
        {
          path: "_dev/controls",
          lazy: async () => {
            const { ControlsPage } = await import("./dev/ControlsPage");
            return { Component: ControlsPage };
          },
        },
        {
          path: "_dev/component/:name",
          lazy: async () => {
            const { ComponentPreviewPage } = await import("./dev/ComponentPreviewPage");
            return { Component: ComponentPreviewPage };
          },
        },
        {
          path: "_dev/page/s3-6",
          lazy: async () => {
            const { S36ShellPage } = await import("./dev/S36ShellPage");
            return { Component: S36ShellPage };
          },
        },
        // U8 解剖定标壳：S3.3.1（agent 字段全集）/ S3.3.2（human 差异）/ S3.3.3（List Editor 五态）
        {
          path: "_dev/page/s3-3-1",
          lazy: async () => {
            const { S331AnatomyPage } = await import("./dev/S33AnatomyPage");
            return { Component: S331AnatomyPage };
          },
        },
        {
          path: "_dev/page/s3-3-2",
          lazy: async () => {
            const { S332AnatomyPage } = await import("./dev/S33AnatomyPage");
            return { Component: S332AnatomyPage };
          },
        },
        {
          path: "_dev/page/s3-3-3",
          lazy: async () => {
            const { S333AnatomyPage } = await import("./dev/S33AnatomyPage");
            return { Component: S333AnatomyPage };
          },
        },
      ]
    : []),
]);

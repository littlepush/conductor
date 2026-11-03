import { createHashRouter, Navigate } from "react-router";

import { AppShell } from "./app/AppShell";
import { SessionConsolePage } from "./pages/SessionConsolePage";
import { SettingsTakeover } from "./features/settings/SettingsTakeover";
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
//
// settings 子树挂在 "/" 常驻父路由下、以全屏覆盖层呈现（2026-11-03 用户
// 反馈：进出设置会把会话实例整体卸载，会话"被关闭"）——AppShell 与
// SessionConsolePage 对 /settings/* 路径保持常驻挂载，会话实例、WS 订阅、
// 已加载的时间线全部存活；设置页渲染在覆盖层里盖住控制台。
export const router = createHashRouter([
  {
    path: "/",
    element: <AppShell />,
    children: [
      // S2 执行台（AppShell）：常驻渲染（不再经路由 children 卸载/重挂），
      // 多实例容器由组件内部按 location 显隐管理；settings 路径下被覆盖层
      // 盖住，实例与 WS 全部保活。
      // 设置子树（覆盖层路由）：见上。
      // 无匹配路径（/、/session/*、未知路径）：渲染父布局本身（AppShell +
      // 常驻 SessionConsolePage），Outlet 输出空——AppShell 已直接常驻渲染会
      // 话容器，这里的空兜底只为路由匹配成功（否则 404 错误页覆盖全屏）。
      { path: "*", element: <SessionConsolePage /> },
      // settings 子树（覆盖层路由）：与 SessionConsolePage 同一 Outlet 位置，
      // 分支切换时 React 复用实例，会话容器不卸载；覆盖层盖住控制台。
      {
        path: "settings",
        element: (
          <>
            <SessionConsolePage />
            <SettingsTakeover />
          </>
        ),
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

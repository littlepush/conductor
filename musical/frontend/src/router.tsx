import { createHashRouter, Navigate } from "react-router";

import { mobileRoutes } from "./mobile/routes";
import { AppShell } from "./app/AppShell";
import { SettingsTakeover } from "./features/settings/SettingsTakeover";
import { AppearancePage } from "./pages/settings/AppearancePage";
import { SkinEditorPage } from "./pages/settings/SkinEditorPage";
import { ServersPage } from "./pages/settings/ServersPage";
import { TemplatesPage } from "./pages/settings/TemplatesPage";
import { TemplateCanvasPage } from "./pages/settings/TemplateCanvasPage";
import { ProvidersPage } from "./pages/settings/ProvidersPage";
import { StoragePage } from "./pages/settings/StoragePage";
import { StatisticsPage } from "./pages/settings/StatisticsPage";
import { ExtensionsPage } from "./pages/settings/ExtensionsPage";
import { AboutPage } from "./pages/settings/AboutPage";
import { DebugPage } from "./pages/settings/DebugPage";

// hash 路由表：界面内部全部用 #/ 路径（不会发给服务器，
// 所以 podium 侧不需要任何单页应用路径回退）。
// 每个 session、每个设置页都有独立 URL，可以直接打开。
// S3 设置系列挂在 SettingsShell（左导航常驻 + 顶栏面包屑）下；
// S2 执行台（AppShell）在 U5 立骨架，当前仍是占位。
//
// settings 子树挂在 "/" 常驻父路由下、以全屏覆盖层呈现（2026-11-03 用户
// 反馈：进出设置会把会话实例整体卸载，会话"被关闭"）——会话容器由
// ConsoleShell 常驻渲染（不经 Outlet），对 /settings/* 路径保持挂载，实例、
// WS 订阅、已加载的时间线全部存活；设置页渲染在覆盖层里盖住控制台。
// 路由出口一律不再渲染 SessionConsolePage（2026-11-03 用户反馈：页面滚到
// 底部出现第二个独立的消息区域——常驻容器 + 路由出口各渲染了一份，整页
// 高度翻倍，滚过第一屏就是第二份）。
export const router = createHashRouter([
  {
    path: "/",
    element: <AppShell />,
    children: [
      // 无匹配路径（/、/session/*、未知路径）：Outlet 输出空——会话容器由
      // ConsoleShell 常驻渲染，这里的空兜底只为路由匹配成功（否则 404 错误
      // 页覆盖全屏）。
      { path: "*", element: null },
      // settings 子树（覆盖层路由）：只渲染覆盖层；会话容器在 ConsoleShell
      // 里常驻，分支切换不卸载。
      {
        path: "settings",
        element: <SettingsTakeover />,
        children: [
          // #/settings 没有独立页面：替换当前历史记录跳转到第一个子页外观，
          // 浏览器后退不会多出一步。将来 settings 有了独立首页，
          // 去掉这个重定向、挂上自己的页面即可。
          { index: true, element: <Navigate to="/settings/appearance" replace /> },
          { path: "appearance", element: <AppearancePage /> },
          // 自定义皮肤编辑器：new = 新建，skin_… = 编辑（musical Issue #123）
          { path: "appearance/custom/:skinId", element: <SkinEditorPage /> },
          { path: "servers", element: <ServersPage /> },
          { path: "templates", element: <TemplatesPage /> },
          { path: "templates/:name", element: <TemplateCanvasPage /> },
          { path: "providers", element: <ProvidersPage /> },
          { path: "storage", element: <StoragePage /> },
          // 走查批 G18：服务器侧统计自 STORAGE 拆出，独立 STATISTICS 页
          { path: "statistics", element: <StatisticsPage /> },
          { path: "extensions", element: <ExtensionsPage /> },
          // S3.9: temporarily switch the Web UI static directory (work item #271; desktop settings only, no mobile entry)
          { path: "debug", element: <DebugPage /> },
          { path: "about", element: <AboutPage /> },
        ],
      },
    ],
  },
  // mobile 路由树（mobile 方案 M0）：与 web 外壳平级，静态前缀 /m 优先于
  // 根路由的 * 兜底匹配。store 与数据层共享，仅外壳分层。
  mobileRoutes,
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
          path: "_dev/page/sub-template",
          lazy: async () => {
            const { SubTemplatePage } = await import("./dev/SubTemplatePage");
            return { Component: SubTemplatePage };
          },
        },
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
        {
          path: "_dev/page/s3-9",
          lazy: async () => {
            const { S39AnatomyPage } = await import("./dev/S39AnatomyPage");
            return { Component: S39AnatomyPage };
          },
        },
        {
          path: "_dev/page/additional-inputs",
          lazy: async () => {
            const { AdditionalInputsAnatomyPage } = await import("./dev/AdditionalInputsAnatomyPage");
            return { Component: AdditionalInputsAnatomyPage };
          },
        },
      ]
    : []),
]);

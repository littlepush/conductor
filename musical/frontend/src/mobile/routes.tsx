// /m 子路由表（mobile 方案 M0）。挂在 router.tsx 顶层，与 web 路由树
// （AppShell + /settings/*）平级；store 与数据层全部共享，仅外壳分层。
import { Navigate } from "react-router";

import { MobileShell } from "./MobileShell";
import { MobileConsolePage } from "./console/MobileConsolePage";
import { MobileHomePage } from "./home/MobileHomePage";
import { MobileSettingsRoot, MobileSettingsDetail } from "./settings/MobileSettingsPages";
import { MobileTemplateCanvasPage } from "./templates/MobileTemplateCanvasPage";

export const mobileRoutes = {
  path: "/m",
  element: <MobileShell />,
  children: [
    // #/m 直开 → 首页；replace 避免多一步后退
    { index: true, element: <Navigate to="/m/home" replace /> },
    { path: "home", element: <MobileHomePage /> },
    // 执行台：无 sid = 空白草稿（M2.4）；:sid 历史会话直开
    { path: "console", element: <MobileConsolePage /> },
    { path: "console/:sid", element: <MobileConsolePage /> },
        // 设置中心：根列表 + push 详情（内容体复用 web pages/settings/*；
    // templates/:name 画布 M6 纵向流水线实装后挂入）
    { path: "settings", element: <MobileSettingsRoot /> },
    { path: "settings/:page", element: <MobileSettingsDetail /> },
    // 模板编辑器：纵向流水线（M6，自由画布的 mobile 版）
    { path: "settings/templates/:name", element: <MobileTemplateCanvasPage /> },
  ],
};

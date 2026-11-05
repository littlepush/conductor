// /m 子路由表（mobile 方案 M0）。挂在 router.tsx 顶层，与 web 路由树
// （AppShell + /settings/*）平级；store 与数据层全部共享，仅外壳分层。
import { Navigate } from "react-router";

import { MobileShell } from "./MobileShell";
import { MobileConsolePage } from "./console/MobileConsolePage";
import { MobileHomePage } from "./home/MobileHomePage";

/** 设置中心占位（M5 阶段实装根列表 + push 栈） */
function MobileSettingsPlaceholder() {
  return (
    <div style={{ padding: 16, color: "var(--text-dim)", fontFamily: "var(--font-mono)" }}>
      SETTINGS · M5 落地中
    </div>
  );
}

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
    { path: "settings/*", element: <MobileSettingsPlaceholder /> },
  ],
};

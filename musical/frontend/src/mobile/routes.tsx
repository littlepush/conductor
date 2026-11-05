// /m 子路由表（mobile 方案 M0）。挂在 router.tsx 顶层，与 web 路由树
// （AppShell + /settings/*）平级；store 与数据层全部共享，仅外壳分层。
import { Navigate } from "react-router";

import { MobileShell } from "./MobileShell";
import { MobileHomePage } from "./home/MobileHomePage";

export const mobileRoutes = {
  path: "/m",
  element: <MobileShell />,
  children: [
    // #/m 直开 → 首页；replace 避免多一步后退
    { index: true, element: <Navigate to="/m/home" replace /> },
    { path: "home", element: <MobileHomePage /> },
  ],
};

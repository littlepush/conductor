import { Outlet } from "react-router";

import { OpenSessionSheet } from "./sessions/OpenSessionSheet";

// /m 路由树布局壳（mobile 方案 M0）：
// - 100dvh 撑满动态视口（手机地址栏收缩时跟随），底部留 safe-area；
// - 不内置顶栏：HOME 顶栏（Logo 组 + 徽章）与执行台顶栏（≡ 标题 ▤ >_ ⋯）
//   结构不同，由各页面自带头部（M0.1 适配规范：顶栏高 48、页面边距 16）。
export function MobileShell() {
  return (
    <main
      style={{
        height: "100dvh",
        display: "flex",
        flexDirection: "column",
        paddingBottom: "env(safe-area-inset-bottom)",
      }}
    >
      <Outlet />
      {/* 打开会话 bottom sheet：全局单例（HOME / 会话抽屉的 NEW SESSION 都从
          web 同款 openSession store 触发） */}
      <OpenSessionSheet />
    </main>
  );
}

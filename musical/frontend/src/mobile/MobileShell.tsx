import { useEffect, useState } from "react";
import { Outlet } from "react-router";

import { OpenSessionSheet } from "./sessions/OpenSessionSheet";

/** 可见视口高度（CSS px）；null = 不支持 VisualViewport，退回 100dvh。 */
function useVisualViewportHeight(): number | null {
  const [height, setHeight] = useState<number | null>(null);
  useEffect(() => {
    const viewport = window.visualViewport;
    if (!viewport) {
      return;
    }
    // 真实键盘（iOS/Android）开合改变的是可见视口，个别浏览器在键盘收起后
    // 不会把布局视口（100dvh）同步恢复，页面下方留下整块空白、滚动区也可能
    // 停在失活状态（2026-11-20 Issue #277 第 6 / 7 项）。这里直接以可见视口
    // 高度为准：键盘收起触发 resize 后壳高度立即恢复，布局重新参与滚动。
    const sync = () => setHeight(Math.round(viewport.height));
    sync();
    viewport.addEventListener("resize", sync);
    viewport.addEventListener("scroll", sync);
    return () => {
      viewport.removeEventListener("resize", sync);
      viewport.removeEventListener("scroll", sync);
    };
  }, []);
  return height;
}

// /m 路由树布局壳（mobile 方案 M0）：
// - 高度跟随可见视口（软键盘开合同步，收起后无底部空白），不支持时退回
//   100dvh（手机地址栏收缩时跟随）；底部留 safe-area；
// - 不内置顶栏：HOME 顶栏（Logo 组 + 徽章）与执行台顶栏（≡ 标题 ▤ >_ ⋯）
//   结构不同，由各页面自带头部（M0.1 适配规范：顶栏高 48、页面边距 16）。
export function MobileShell() {
  const viewportHeight = useVisualViewportHeight();
  return (
    <main
      style={{
        height: viewportHeight ?? "100dvh",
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

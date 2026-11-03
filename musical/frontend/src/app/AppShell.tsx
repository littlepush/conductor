import { Outlet } from "react-router";

import { ConsoleShell } from "../features/console/ConsoleShell";
import { OpenSessionModal } from "../features/open-session/OpenSessionModal";
import { activeFixture } from "../lib/fixture";

// S2 执行台外壳（AppShell 路由槽）：ConsoleShell 三栏骨架 + S1 打开会话弹窗。
// U4 的占位顶栏（临时 NEW SESSION 入口）已随 U5 侧栏正式入口落地而移除。
// fixture 态（s1 / s1-1 / s1-2）：设计稿弹窗背板是抽象空背景，顶栏与三栏
// 会透过 scrim 形成设计稿里不存在的墨迹——此时渲染空壳，只留弹窗。
export function AppShell() {
  const fixtureName = activeFixture();
  const blankBehind = fixtureName === "s1" || fixtureName === "s1-1" || fixtureName === "s1-2";

  if (blankBehind) {
    return (
      <div style={{ height: "100%" }}>
        <OpenSessionModal />
      </div>
    );
  }

  return (
    <div style={{ height: "100%" }}>
      {/*
        ConsoleShell 常驻（含全部会话实例）；Outlet 渲染 settings 子树的
        全屏覆盖层（/settings/* 时），盖住控制台；会话路径时 Outlet 为空。
      */}
      <ConsoleShell />
      <Outlet />
      <OpenSessionModal />
    </div>
  );
}

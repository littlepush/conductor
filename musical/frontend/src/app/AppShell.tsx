import { Link, Outlet } from "react-router";

import { OpenSessionModal } from "../features/open-session/OpenSessionModal";
import { activeFixture } from "../lib/fixture";
import { useOpenSessionStore } from "../stores/openSession";

/**
 * S2 执行台外壳占位（U5 立骨架时替换）：顶栏 + 内容区。
 * U4 在占位顶栏加了一个临时 NEW SESSION 按钮——S1 打开会话弹窗的当前唯一
 * 入口（设计里的正式入口是 S2 侧栏 NEW SESSION，侧栏本身 U5 才建）；
 * U5 建侧栏时本按钮随占位一起被替换。
 * fixture 态（s1 / s1-1 / s1-2）：设计稿弹窗背板是抽象空背景，顶栏与占位内容
 * 会透过 scrim 形成设计稿里不存在的墨迹——此时渲染空壳，只留弹窗。
 */
export function AppShell() {
  const openModal = useOpenSessionStore((s) => s.openModal);
  const fixtureName = activeFixture();
  const blankBehind = fixtureName === "s1" || fixtureName === "s1-1" || fixtureName === "s1-2";

  if (blankBehind) {
    return (
      <div className="app-shell">
        <OpenSessionModal />
      </div>
    );
  }

  return (
    <div className="app-shell">
      <header className="app-topbar">
        <span className="app-logo">CONDUCTOR</span>
        <nav className="app-nav">
          <button type="button" className="app-new-session" onClick={() => openModal()}>
            + NEW SESSION
          </button>
          <Link to="/">CONSOLE</Link>
          <Link to="/settings">SETTINGS</Link>
        </nav>
        <span className="app-topbar-spacer" />
      </header>
      <main className="app-content">
        <Outlet />
      </main>
      <OpenSessionModal />
    </div>
  );
}

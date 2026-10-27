import { Link, Outlet } from "react-router";

import { SkinSwitcher } from "./SkinSwitcher";

/** 应用外壳占位：顶栏（logo + 导航 + 皮肤切换）+ 内容区。 */
export function AppShell() {
  return (
    <div className="app-shell">
      <header className="app-topbar">
        <span className="app-logo">CONDUCTOR</span>
        <nav className="app-nav">
          <Link to="/">CONSOLE</Link>
          <Link to="/settings">SETTINGS</Link>
        </nav>
        <span className="app-topbar-spacer" />
        <SkinSwitcher />
      </header>
      <main className="app-content">
        <Outlet />
      </main>
    </div>
  );
}

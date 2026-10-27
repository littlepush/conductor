import { Link, Outlet } from "react-router";

/** S2 执行台外壳占位（U5 立骨架时替换）：顶栏 + 内容区。 */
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
      </header>
      <main className="app-content">
        <Outlet />
      </main>
    </div>
  );
}

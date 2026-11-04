// 设置中心关闭时的回跳路由记录（Issue #59：关闭设置回到进入前的路由）。
//
// 记录入口 = AppShell 的路由位置副作用（app/AppShell.tsx 调 rememberConsoleLocation）。
// 不能靠 hashchange 监听：react-router 的 hash history 底层用 history.pushState
// 改地址（不真的改 location.hash），应用内导航不会触发 hashchange——旧实现挂在
// hashchange 上，returnPath 永远停在页面加载时的旧值，关闭设置就回到错误的
// 会话（2026-11-04 用户反馈：选中 session 1 进设置，回来变成 session 2；选
// session 3 也回到 session 2，都是同一个滞留旧值）。
//
// 路径另存一份 sessionStorage（2026-11-04 用户反馈：设置页里刷新浏览器，内存
// 记录清零，重新初始化时当前路由是 /settings 被跳过，关闭会落到 "/"）：
// sessionStorage 按标签页隔离，刷新后关闭设置仍回最后一次控制台路由，跨标签
// 不串。模块加载时从 sessionStorage 读回一次。

import { SETTINGS_RETURN_PATH_KEY } from "../../lib/storage/keys";

let returnPath: string | null = typeof window !== "undefined"
  ? window.sessionStorage.getItem(SETTINGS_RETURN_PATH_KEY)
  : null;

/** 路由位置的最小结构（与 react-router 的 Location 结构兼容）。 */
export interface ReturnPathLocation {
  pathname: string;
  search: string;
}

/**
 * 记录一次路由位置：只记不在 /settings 下的路径（设置内的子页切换、
 * /settings 入口都不更新回跳目标）。AppShell 在每次路由变化时调用。
 */
export function rememberConsoleLocation(location: ReturnPathLocation): void {
  const path = `${location.pathname}${location.search}`;
  // 按路径段精确判断是否在设置页下，避免把 /settingsX 之类的路径误判成设置页
  if (location.pathname === "/settings" || location.pathname.startsWith("/settings/")) {
    return;
  }
  returnPath = path;
  window.sessionStorage.setItem(SETTINGS_RETURN_PATH_KEY, path);
}

/** 关闭设置时的回跳目标：最近一次控制台路由；没有记录（应用直接打开在设置页）落到 "/"。 */
export function settingsReturnPath(): string {
  return returnPath ?? "/";
}

/** 清空记录（测试用）：内存与 sessionStorage 一起清。 */
export function resetReturnPathForTest(): void {
  returnPath = null;
  window.sessionStorage.removeItem(SETTINGS_RETURN_PATH_KEY);
}

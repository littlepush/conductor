// 路由订阅同步激活（会话页多实例正式方案 §4.4）：router.subscribe 在 React
// 渲染前同步执行——路由命中 /session/:sid 时 touch 实例注册表 + 当前服务器跟随
// （决策 D2：看哪台服务器的会话，终端面板 / 顶栏版本号 / 面板折叠记忆就跟到哪台）。
// 这是「哪个实例可见」的唯一激活入口：四个导航入口（侧栏 / S1 弹窗 / S3.1 /
// 发送新建）只需照常 navigate；浏览器后退 / 前进、手输 URL、书签直达同样被覆盖
// ——路由变化必然先经过订阅回调，再触发 React 渲染。
//
// 口径：
// - ?server= 参数解析归属服务器；缺省回退当前服务器（既有行为锁定：会话不属于
//   当前服务器时按 not-found 呈现空时间线，activeServer 留在当前服务器不动）；
// - 服务器不在清单内（伪造参数 / 已删除）：不进注册表、不切当前服务器，
//   路由级提示由页面渲染（既有行为）；
// - 空白草稿页（/）与其余路径：不 touch、不淘汰，已挂载实例全部隐藏保留；
// - 离线服务器的会话照常挂载（审阅补充的离线打开规则），呈现既有离线态，
//   恢复在线后由实例组件的订阅副作用自动重订阅补拉。
//
// URL 规范化（阶段 2 审阅 P2 修复）：无 ?server= 参数的会话路由由本模块
// 做一次 replace 导航把参数补写进 URL——手输 / 书签 / 无参直达进来的地址
// 与「参数 ?? activeServerId」的下游键推导（Inspector / 右栏窄轨统计等）
// 存在漂移窗口：终端 SERVER chip 显式切服务器只动 activeServer 不动路由，
// 无参 URL 的键推导会从 s1/cs_x 漂成 s2/cs_x（右栏空白直到下次路由导航）。
// 规范化后所有下游只吃参数，整类漂移消除；无效服务器（不在清单）不补参
// （not-found 口径不动），replace 不污染历史。

import { useFileViewerStore } from "../stores/fileViewer";
import { useOpenedSessionsStore } from "../stores/openedSessions";
import { useServersStore } from "../stores/servers";
import { useSessionInstancesStore, type SessionInstanceRef } from "../stores/sessionInstances";

/** 路由位置的最小结构（与 react-router 的 Location 结构兼容，便于单测直传）。 */
export interface RouteLocation {
  pathname: string;
  search: string;
}

const SESSION_PATH = /^\/session\/([^/]+)$/;

/**
 * 同步一次路由 → 实例注册表 + 当前服务器。命中会话路由且归属服务器有效返回
 * true；其余路径 / 无效服务器返回 false（不 touch、不切服务器）。
 */
export function syncSessionRoute(location: RouteLocation): boolean {
  const match = SESSION_PATH.exec(location.pathname);
  if (!match) {
    return false;
  }
  const sessionId = decodeURIComponent(match[1]);
  const servers = useServersStore.getState();
  const serverId =
    new URLSearchParams(location.search).get("server") ?? servers.activeServerId;
  // 服务器不在清单内（伪造参数 / 已删除）：不进注册表，路由级提示由页面渲染
  if (!serverId || !servers.servers.some((item) => item.id === serverId)) {
    return false;
  }
  const ref: SessionInstanceRef = { serverId, sessionId };
  const evicted = useSessionInstancesStore.getState().touch(ref);
  // 走查批 G3：路由命中会话 = 「打开」的唯一入口（侧栏 / S1 弹窗 / 发送新建 /
  // URL 直达都汇到这里），登记进已打开清单（清单跟服务端走，api.md §4.6，
  // 侧栏数据源）
  useOpenedSessionsStore.getState().register(serverId, sessionId);
  if (evicted) {
    // LRU 淘汰（打开第 9 个）：草稿保留（用户输入优先保护），
    // 只做抽屉归属清理——抽屉展示的文件属于被淘汰实例时关闭抽屉
    const target = useFileViewerStore.getState().target;
    if (
      target &&
      target.serverId === evicted.serverId &&
      target.sessionId === evicted.sessionId
    ) {
      useFileViewerStore.getState().close();
    }
  }
  servers.setActiveServer(serverId);
  return true;
}

/**
 * URL 规范化（阶段 2 审阅 P2 修复）：会话路由缺 ?server= 参数时，返回把
 * 当前服务器补写进 search 的替换路径（replace 导航用）；已有参数 /
 * 非会话路由 / 当前服务器不在清单内返回 null（不动 URL）。
 * 补写的服务器与 syncSessionRoute 缺省回退的解析口径一致，所以规范化
 * 不改变任何行为，只是让下游键推导从此只吃参数。
 */
export function sessionRouteWithServerParam(location: RouteLocation): string | null {
  const match = SESSION_PATH.exec(location.pathname);
  if (!match) {
    return null;
  }
  const search = new URLSearchParams(location.search);
  if (search.get("server")) {
    return null;
  }
  const servers = useServersStore.getState();
  if (!servers.activeServerId || !servers.servers.some((item) => item.id === servers.activeServerId)) {
    // 无效当前服务器：不补参（与 not-found 口径一致，路由级提示由页面渲染）
    return null;
  }
  search.set("server", servers.activeServerId);
  return `${location.pathname}?${search.toString()}`;
}

/** 解析 window.location（hash 路由）：# 之后第一段为 pathname，其余为 search。 */
export function currentRouteLocation(): RouteLocation {
  const raw = window.location.hash.replace(/^#/, "");
  const queryAt = raw.indexOf("?");
  if (queryAt < 0) {
    return { pathname: raw || "/", search: "" };
  }
  return { pathname: raw.slice(0, queryAt), search: raw.slice(queryAt) };
}

/**
 * 应用启动时调用一次（渲染前）：先同步当前 URL（直达 / 刷新场景），
 * 再订阅后续路由变化。先于 RouterProvider 注册，回调先于 React 渲染执行。
 * 订阅回调里顺带做 URL 规范化（无参会话路由补写 ?server=，replace 不污染历史）。
 */
export function installSessionRouteSync(router: {
  subscribe: (listener: (args: { location: RouteLocation }) => void) => () => void;
  navigate: (to: string, options?: { replace?: boolean }) => unknown;
}): void {
  const normalize = (location: RouteLocation) => {
    const target = sessionRouteWithServerParam(location);
    if (target) {
      void router.navigate(target, { replace: true });
    }
  };
  syncSessionRoute(currentRouteLocation());
  normalize(currentRouteLocation());
  router.subscribe(({ location }) => {
    syncSessionRoute(location);
    normalize(location);
  });
}

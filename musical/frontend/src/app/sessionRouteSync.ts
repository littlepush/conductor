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

import { useFileViewerStore } from "../stores/fileViewer";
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
 */
export function installSessionRouteSync(router: {
  subscribe: (listener: (args: { location: RouteLocation }) => void) => () => void;
}): void {
  syncSessionRoute(currentRouteLocation());
  router.subscribe(({ location }) => {
    syncSessionRoute(location);
  });
}

// stand「打开 Web 控制台」的配套引导（stand 设计方案 §4.12）：
// 页面加载时若地址栏带页面级 ?token=（位于 # 之前，与 hash 路由内部的
// ?server= 无关），把它升级为同源 LOCAL 服务器条目的 token 型鉴权并持久化，
// 随后用 replaceState 从地址栏清除 token——地址栏与浏览器历史都不残留凭证，
// 之后从收藏夹直接打开 /web/ 也无需再配（localStorage 已持久）。
// 参数为空时不做任何事，既有行为不变；用户在设置页手工配置的其他服务器条目
// 不受影响（本引导只动 LOCAL 条目）。
// 必须在 initServers() 之前调用：引导先把升级后的清单写进存储，
// initServers 读到的就是已升级的条目。

import { loadServers, saveServers } from "../lib/storage/servers";
import { makeLocalServer } from "../stores/servers";

/** LOCAL 条目的固定 id（stores/servers.ts 的 makeLocalServer 同款）。 */
const LOCAL_SERVER_ID = "srv_local";

/** 从查询串里取 token；空串与缺省都视为没有。 */
export function readTokenParam(search: string): string | null {
  const token = new URLSearchParams(search).get("token");
  return token ? token : null;
}

/** 把 token 升级进 LOCAL 服务器条目（没有则重建）并持久化；返回升级后的清单。 */
export function applyTokenToLocalServer(token: string): void {
  const servers = loadServers();
  const index = servers.findIndex((server) => server.id === LOCAL_SERVER_ID);
  if (index >= 0) {
    servers[index] = { ...servers[index], auth: { type: "token", token } };
  } else {
    servers.push({ ...makeLocalServer(window.location.origin), auth: { type: "token", token } });
  }
  saveServers(servers);
}

/** 从地址栏清除 token（保留其余查询参数与 hash），不留浏览器历史记录。 */
export function clearTokenFromAddressBar(): void {
  const params = new URLSearchParams(window.location.search);
  if (!params.has("token")) {
    return;
  }
  params.delete("token");
  const query = params.toString();
  const url = window.location.pathname + (query ? `?${query}` : "") + window.location.hash;
  window.history.replaceState(null, "", url);
}

/** 启动引导入口（main.tsx 在 initServers 之前调用）：有 token 就升级鉴权并清地址栏。 */
export function applyTokenBootstrap(): void {
  const token = readTokenParam(window.location.search);
  if (!token) {
    return;
  }
  applyTokenToLocalServer(token);
  clearTokenFromAddressBar();
}

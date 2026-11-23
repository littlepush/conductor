// conductor 代理入口的启动引导（work item 288，设计文档 §8）：
// 从 /p/{service_id}/web/ 装载时，把「当前来源 + /p/{service_id}」登记为默认
// 服务器（同源 Cookie 就是凭证，鉴权固定 NONE），并把服务器名对齐 conductor
// 服务列表里的名称；本地入口维持既有行为，不新增条目。
//
// 三件事：
// 1. ensureProxyServer（渲染前、同步）：条目进清单并设为当前服务器；
// 2. refreshProxyServerName（渲染后、异步）：GET /api/conductor/services 对齐
//    名称；会话过期（401）跳 /login?next=…，登录成功后回到本页；
// 3. 401 兜底（渲染后注册）：运行中任意 API 收到 401 时先向 conductor
//    核实会话，确认过期才跳登录——避免把 podium 自己的 401 误判成会话过期。
//
// fetch/WebSocket 的地址拼接无需改动：REST 与 WS 都按服务器条目的 baseUrl
// 拼 URL（lib/api/request.ts、lib/ws/frames.ts），前缀随 baseUrl 生效。

import { detectProxyEntry, proxyBaseUrl, proxyServerId } from "../lib/proxyEntry";
import { setUnauthorizedHandler } from "../lib/api/request";
import { loadServers, saveActiveServerId, saveServers } from "../lib/storage/servers";
import { useServersStore } from "../stores/servers";
import type { ProxyEntry } from "../lib/proxyEntry";

/** conductor 服务列表条目（§6：items[{id,name,...}]，本引导只消费 id 与 name）。 */
interface ConductorServiceItem {
  id?: unknown;
  name?: unknown;
}

/** 代理入口条目名在名称对齐前的占位；对齐成功后即被服务列表里的名称替换。 */
const PLACEHOLDER_NAME = "REMOTE";

/**
 * 渲染前的同步引导：代理条目存在则校正 baseUrl 与鉴权形态，不存在则登记；
 * 无论清单里有什么，代理入口装载时当前服务器都是该条目（设计文档 §8：
 * 代理入口把默认服务地址设为当前来源加 /p/{id}）。
 */
export function ensureProxyServer(origin: string, entry: ProxyEntry): void {
  const serverId = proxyServerId(entry.serviceId);
  const baseUrl = proxyBaseUrl(origin, entry.serviceId);
  const servers = loadServers();
  const index = servers.findIndex((server) => server.id === serverId);
  if (index >= 0) {
    // 已有该服务的条目：地址按当前前缀校正，鉴权固定 NONE（凭证就是同源 Cookie）。
    servers[index] = { ...servers[index], baseUrl, auth: { type: "none" } };
  } else {
    servers.push({
      id: serverId,
      name: PLACEHOLDER_NAME,
      baseUrl,
      auth: { type: "none" },
      createdAt: new Date().toISOString(),
    });
  }
  saveServers(servers);
  saveActiveServerId(serverId);
  // 与 initServers 同款：存储先行，store 状态随后（渲染前不经过 zustand 动作）。
  useServersStore.setState({ servers, activeServerId: serverId });
}

/** 会话过期：跳登录页并带上回跳地址（设计文档 §8）。防重入，跳转只发一次。 */
let redirectingToLogin = false;

export function redirectToLoginForExpiredSession(): void {
  if (redirectingToLogin) return;
  redirectingToLogin = true;
  const current = window.location.pathname + window.location.search;
  window.location.assign(`/login?next=${encodeURIComponent(current)}`);
}

/**
 * 向 conductor 核实网站会话；确认过期才跳登录。
 * conductor 可达且会话有效（或核实失败）时不动——界面上已有该次请求自己的错误呈现。
 */
async function verifySessionThenRedirect(): Promise<void> {
  try {
    const response = await fetch("/api/conductor/me", { headers: { Accept: "application/json" } });
    if (response.status === 401) {
      redirectToLoginForExpiredSession();
    }
  } catch {
    // conductor 不可达：不跳转，避免把网络故障放大成登录页循环。
  }
}

/**
 * 渲染后引导：对齐服务器名 + 注册 401 兜底。只在代理入口装载时调用。
 */
export function startProxyEntrySession(entry: ProxyEntry): void {
  const serverId = proxyServerId(entry.serviceId);
  // 运行中的 401 一律先核实会话再决定是否跳登录（本地入口不注册，行为不变）。
  setUnauthorizedHandler(() => {
    void verifySessionThenRedirect();
  });
  void refreshProxyServerName(serverId, entry.serviceId);
}

/** GET /api/conductor/services，把清单里该服务的名称写进服务器条目。 */
export async function refreshProxyServerName(serverId: string, serviceId: string): Promise<void> {
  let items: ConductorServiceItem[];
  try {
    const response = await fetch("/api/conductor/services", {
      headers: { Accept: "application/json" },
    });
    if (response.status === 401) {
      redirectToLoginForExpiredSession();
      return;
    }
    if (!response.ok) {
      return; // 名称对齐失败不阻塞控制台，占位名继续可用
    }
    const body = (await response.json()) as { items?: ConductorServiceItem[] };
    items = Array.isArray(body.items) ? body.items : [];
  } catch {
    return; // 网络失败同上
  }
  const match = items.find((item) => item.id === serviceId);
  const name = typeof match?.name === "string" && match.name ? match.name : null;
  if (!name) return;
  const store = useServersStore.getState();
  if (store.servers.some((server) => server.id === serverId)) {
    store.updateServer(serverId, { name });
  }
}

/** 启动引导入口（main.tsx 调用）：识别代理入口并执行两段引导；本地入口为空操作。 */
export function applyProxyEntryBootstrap(): ProxyEntry | null {
  const entry = detectProxyEntry(window.location.pathname);
  if (!entry) {
    return null;
  }
  ensureProxyServer(window.location.origin, entry);
  return entry;
}

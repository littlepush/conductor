import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { RouterProvider } from "react-router";

import { AppProviders } from "./app/providers";
import { applyProxyEntryBootstrap, startProxyEntrySession } from "./app/proxyEntryBootstrap";
import { installServerEventSync } from "./app/serverEventSync";
import { installServerRemovalSync } from "./app/serverRemovalSync";
import { applyTokenBootstrap } from "./app/tokenBootstrap";
import { installSessionRouteSync } from "./app/sessionRouteSync";
import { installDevConsole } from "./dev/console";
import { router } from "./router";
import { routeEntryForDevice } from "./lib/platform";
import { refreshCustomSkins, reconcileCustomSkinSelection } from "./stores/customSkins";
import { refreshOpenedSessions } from "./stores/openedSessions";
import { initInstanceUi } from "./stores/instanceUi";
import { initPanels } from "./stores/panels";
import { initServers, useServersStore } from "./stores/servers";
import { initUiPrefs } from "./stores/ui";
import "./styles/tokens.css";
import "./styles/fonts.css";
import "./styles/base.css";

// 渲染前先应用本地存储的皮肤（默认 terminal）与右栏折叠（默认展开），避免首屏闪烁
initUiPrefs();
// 渲染前平台分流（mobile 方案 M0）：移动设备 + 无手动偏好 + 不在 /m →
// replace 到 /m/home；手动切换过或已在 /m 时不动（URL 可分享、后退不弹跳）
routeEntryForDevice();
// 渲染前先消费页面级 ?token=（stand 打开控制台的鉴权衔接，stand 方案 §4.12）：
// 升级 LOCAL 条目鉴权 → replaceState 清除地址栏，必须在 initServers 之前，
// 这样 initServers 读到的就是升级后的清单
applyTokenBootstrap();
// Detect the conductor proxied entry before render (work item 288, design
// doc §8): a load from /p/{service_id}/web/ registers "origin + /p/{id}" as
// the active server. Storage is written before initServers so the list it
// reads already contains the entry. Local loads get null.
const proxyEntry = applyProxyEntryBootstrap();
// 渲染前初始化服务器清单：首次打开登记同源 LOCAL 并设为当前（§3.3-①）
initServers(window.location.origin);
// 渲染前读入侧栏折叠记忆（conductor.panels 只剩侧栏折叠；终端开合是内存态，
// 见 terminalSessions store；右栏折叠已并入 initUiPrefs 的全局偏好）
initPanels();
initInstanceUi();
// Post-render bootstrap of the proxied entry (work item 288): register the
// 401 session-verification fallback and align the server name from the
// conductor service list. Runs after the stores are initialized.
if (proxyEntry) {
  startProxyEntrySession(proxyEntry);
}
// 渲染前注册路由订阅同步激活：#/session/:sid 在渲染前 touch 实例注册表 +
// 当前服务器跟随（会话页多实例方案 §4.4）
installSessionRouteSync(router);
// 路由同步登记之后：启动拉取已打开会话清单（api.md §4.6，清单跟服务端走）。
// 全量重建以成功响应为准；启动竞态（刷新先于登记返回）由 store 的登记回调收敛
void refreshOpenedSessions();
// 同节奏拉取自定义皮肤库（api.md §4.8，musical Issue #123）：清单到位后重建
// 运行时变量注入并核对选中（选中的自定义皮肤被删 / 不在本服务器 → 回退 terminal）
void refreshCustomSkins();
// 换激活服务器时核对皮肤选中：选中的自定义皮肤在新服务器不存在 → 回退 terminal
useServersStore.subscribe((state, prev) => {
  if (state.activeServerId !== prev.activeServerId) {
    reconcileCustomSkinSelection();
  }
});
// 渲染前注册服务器删除联动：清单里消失的服务器 → 其全部实例关闭（方案 §4.3）
installServerRemovalSync();
// 渲染前注册会话列表实时同步（api.md §7 服务器作用域通知帧）：任一端新建 /
// 删除会话、清单登记 / 移除、改名，其他端侧栏秒级跟上
installServerEventSync();
// DEV 构建暴露控制台句柄，供数据层手动冒烟（不进生产产物）
if (import.meta.env.DEV) {
  installDevConsole();
}

const rootEl = document.getElementById("root");
if (!rootEl) {
  throw new Error("Cannot find the #root mount point");
}

createRoot(rootEl).render(
  <StrictMode>
    <AppProviders>
      <RouterProvider router={router} />
    </AppProviders>
  </StrictMode>,
);

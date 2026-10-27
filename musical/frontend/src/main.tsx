import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { RouterProvider } from "react-router";

import { AppProviders } from "./app/providers";
import { installDevConsole } from "./dev/console";
import { router } from "./router";
import { initPanels } from "./stores/panels";
import { initServers } from "./stores/servers";
import { initUiPrefs } from "./stores/ui";
import "./styles/tokens.css";
import "./styles/fonts.css";
import "./styles/base.css";

// 渲染前先应用本地存储的皮肤与密度（默认 terminal + standard），避免首屏闪烁
initUiPrefs();
// 渲染前初始化服务器清单：首次打开登记同源 LOCAL 并设为当前（§3.3-①）
initServers(window.location.origin);
// 渲染前读入面板折叠记忆（conductor.panels，S2 侧栏 / 右栏 / 终端开关）
initPanels();
// DEV 构建暴露控制台句柄，供数据层手动冒烟（不进生产产物）
if (import.meta.env.DEV) {
  installDevConsole();
}

const rootEl = document.getElementById("root");
if (!rootEl) {
  throw new Error("找不到 #root 挂载点");
}

createRoot(rootEl).render(
  <StrictMode>
    <AppProviders>
      <RouterProvider router={router} />
    </AppProviders>
  </StrictMode>,
);

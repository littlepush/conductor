import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { RouterProvider } from "react-router";

import { router } from "./router";
import { initUiPrefs } from "./stores/ui";
import "./styles/tokens.css";
import "./styles/fonts.css";
import "./styles/base.css";

// 渲染前先应用本地存储的皮肤与密度（默认 terminal + standard），避免首屏闪烁
initUiPrefs();

const rootEl = document.getElementById("root");
if (!rootEl) {
  throw new Error("找不到 #root 挂载点");
}

createRoot(rootEl).render(
  <StrictMode>
    <RouterProvider router={router} />
  </StrictMode>,
);

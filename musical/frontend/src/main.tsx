import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { RouterProvider } from "react-router";

import { AppProviders } from "./app/providers";
import { applyProxyEntryBootstrap, startProxyEntrySession } from "./app/proxyEntryBootstrap";
import { installServerEventSync } from "./app/serverEventSync";
import { applyTokenBootstrap } from "./app/tokenBootstrap";
import { installSessionRouteSync } from "./app/sessionRouteSync";
import { installDevConsole } from "./dev/console";
import { router } from "./router";
import { routeEntryForDevice } from "./lib/platform";
import { refreshCustomSkins } from "./stores/customSkins";
import { refreshOpenedSessions } from "./stores/openedSessions";
import { initInstanceUi } from "./stores/instanceUi";
import { initPanels } from "./stores/panels";
import { initServers } from "./stores/servers";
import { initUiPrefs } from "./stores/ui";
import "./styles/tokens.css";
import "./styles/fonts.css";
import "./styles/base.css";


initUiPrefs();


routeEntryForDevice();



applyTokenBootstrap();
// Detect the Site prefix before initializing the one Podium target.
const proxyEntry = applyProxyEntryBootstrap();

initServers(window.location.origin, window.location.pathname);


initPanels();
initInstanceUi();
// Site entries keep the runtime 401 session-verification fallback.
if (proxyEntry) {
  startProxyEntrySession();
}


installSessionRouteSync(router);


void refreshOpenedSessions();


void refreshCustomSkins();

installServerEventSync();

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

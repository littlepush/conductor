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


initUiPrefs();


routeEntryForDevice();



applyTokenBootstrap();
// Detect the conductor proxied entry before render (work item 288, design
// doc §8): a load from /p/{service_id}/web/ registers "origin + /p/{id}" as
// the active server. Storage is written before initServers so the list it
// reads already contains the entry. Local loads get null.
const proxyEntry = applyProxyEntryBootstrap();

initServers(window.location.origin);


initPanels();
initInstanceUi();
// Post-render bootstrap of the proxied entry (work item 288): register the
// 401 session-verification fallback and align the server name from the
// conductor service list. Runs after the stores are initialized.
if (proxyEntry) {
  startProxyEntrySession(proxyEntry);
}


installSessionRouteSync(router);


void refreshOpenedSessions();


void refreshCustomSkins();

useServersStore.subscribe((state, prev) => {
  if (state.activeServerId !== prev.activeServerId) {
    reconcileCustomSkinSelection();
  }
});

installServerRemovalSync();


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

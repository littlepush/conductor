// Mobile routes are mounted beside the web routes. Both route trees share
// stores and data access while using separate layout components.
import { Navigate } from "react-router";

import { MobileShell } from "./MobileShell";
import { MobileConsolePage } from "./console/MobileConsolePage";
import { MobileHomePage } from "./home/MobileHomePage";
import { MobileSettingsRoot, MobileSettingsDetail } from "./settings/MobileSettingsPages";
import { MobileTemplateCanvasPage } from "./templates/MobileTemplateCanvasPage";

export const mobileRoutes = {
  path: "/m",
  element: <MobileShell />,
  children: [
    // #/m 直开 → 首页；replace 避免多一步后退
    { index: true, element: <Navigate to="/m/home" replace /> },
    { path: "home", element: <MobileHomePage /> },
    // Without a session ID, the console opens a blank draft.
    { path: "console", element: <MobileConsolePage /> },
    { path: "console/:sid", element: <MobileConsolePage /> },
    // Settings use a root list and detail pages that reuse web content.
    { path: "settings", element: <MobileSettingsRoot /> },
    { path: "settings/:page", element: <MobileSettingsDetail /> },
    // The mobile template editor renders an ordered vertical flow.
    { path: "settings/templates/:name", element: <MobileTemplateCanvasPage /> },
  ],
};

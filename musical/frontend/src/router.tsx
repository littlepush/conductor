import { createHashRouter, Navigate } from "react-router";

import { mobileRoutes } from "./mobile/routes";
import { AppShell } from "./app/AppShell";
import { SettingsTakeover } from "./features/settings/SettingsTakeover";
import { AppearancePage } from "./pages/settings/AppearancePage";
import { SkinEditorPage } from "./pages/settings/SkinEditorPage";
import { ServersPage } from "./pages/settings/ServersPage";
import { TemplatesPage } from "./pages/settings/TemplatesPage";
import { TemplateCanvasPage } from "./pages/settings/TemplateCanvasPage";
import { ProvidersPage } from "./pages/settings/ProvidersPage";
import { StoragePage } from "./pages/settings/StoragePage";
import { StatisticsPage } from "./pages/settings/StatisticsPage";
import { ExtensionsPage } from "./pages/settings/ExtensionsPage";
import { AboutPage } from "./pages/settings/AboutPage";
import { DebugPage } from "./pages/settings/DebugPage";






//







export const router = createHashRouter([
  {
    path: "/",
    element: <AppShell />,
    children: [



      { path: "*", element: null },


      {
        path: "settings",
        element: <SettingsTakeover />,
        children: [



          { index: true, element: <Navigate to="/settings/appearance" replace /> },
          { path: "appearance", element: <AppearancePage /> },

          { path: "appearance/custom/:skinId", element: <SkinEditorPage /> },
          { path: "servers", element: <ServersPage /> },
          { path: "templates", element: <TemplatesPage /> },
          { path: "templates/:name", element: <TemplateCanvasPage /> },
          { path: "providers", element: <ProvidersPage /> },
          { path: "storage", element: <StoragePage /> },

          { path: "statistics", element: <StatisticsPage /> },
          { path: "extensions", element: <ExtensionsPage /> },
          // S3.9: temporarily switch the Web UI static directory (work item #271; desktop settings only, no mobile entry)
          { path: "debug", element: <DebugPage /> },
          { path: "about", element: <AboutPage /> },
        ],
      },
    ],
  },


  mobileRoutes,




  ...(import.meta.env.DEV
    ? [
        {
          path: "_dev/controls",
          lazy: async () => {
            const { ControlsPage } = await import("./dev/ControlsPage");
            return { Component: ControlsPage };
          },
        },
        {
          path: "_dev/component/:name",
          lazy: async () => {
            const { ComponentPreviewPage } = await import("./dev/ComponentPreviewPage");
            return { Component: ComponentPreviewPage };
          },
        },
        {
          path: "_dev/page/s3-6",
          lazy: async () => {
            const { S36ShellPage } = await import("./dev/S36ShellPage");
            return { Component: S36ShellPage };
          },
        },

        {
          path: "_dev/page/sub-template",
          lazy: async () => {
            const { SubTemplatePage } = await import("./dev/SubTemplatePage");
            return { Component: SubTemplatePage };
          },
        },
        {
          path: "_dev/page/s3-3-1",
          lazy: async () => {
            const { S331AnatomyPage } = await import("./dev/S33AnatomyPage");
            return { Component: S331AnatomyPage };
          },
        },
        {
          path: "_dev/page/s3-3-2",
          lazy: async () => {
            const { S332AnatomyPage } = await import("./dev/S33AnatomyPage");
            return { Component: S332AnatomyPage };
          },
        },
        {
          path: "_dev/page/s3-3-3",
          lazy: async () => {
            const { S333AnatomyPage } = await import("./dev/S33AnatomyPage");
            return { Component: S333AnatomyPage };
          },
        },
        {
          path: "_dev/page/s3-9",
          lazy: async () => {
            const { S39AnatomyPage } = await import("./dev/S39AnatomyPage");
            return { Component: S39AnatomyPage };
          },
        },
        {
          path: "_dev/page/additional-inputs",
          lazy: async () => {
            const { AdditionalInputsAnatomyPage } = await import("./dev/AdditionalInputsAnatomyPage");
            return { Component: AdditionalInputsAnatomyPage };
          },
        },
      ]
    : []),
]);

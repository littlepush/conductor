



import { QueryClient } from "@tanstack/react-query";


export const queryClient = new QueryClient({
  defaultOptions: {
    queries: {

      retry: 1,
      staleTime: 5_000,
    },
  },
});


export const queryKeys = {

  health: (serverId: string) => [serverId, "health"] as const,



  healthProbe: (serverId: string) => [serverId, "health", "probe"] as const,

  sessions: (serverId: string) => [serverId, "sessions"] as const,

  session: (serverId: string, sessionId: string) => [serverId, "sessions", sessionId] as const,

  turns: (serverId: string, sessionId: string) => [serverId, "sessions", sessionId, "turns"] as const,

  turn: (serverId: string, sessionId: string, turnId: string) =>
    [serverId, "sessions", sessionId, "turns", turnId] as const,

  metadata: (serverId: string, workdir: string | undefined) =>
    [serverId, "metadata", workdir ?? ""] as const,

  providers: (serverId: string) => [serverId, "providers"] as const,

  templates: (serverId: string) => [serverId, "templates"] as const,

  template: (serverId: string, name: string) => [serverId, "templates", name] as const,

  templateCanvas: (serverId: string, name: string) => [serverId, "templates", name, "canvas"] as const,

  lastSelected: (serverId: string) => [serverId, "last-selected"] as const,

  stats: (serverId: string, dailyDays: 7 | 30) => [serverId, "stats", dailyDays] as const,
  /** Webroot settings (S3.9 Debug; GET / PUT /api/settings/webroot) */
  webroot: (serverId: string) => [serverId, "settings", "webroot"] as const,

  fsList: (serverId: string, sessionId: string, path: string) =>
    [serverId, "sessions", sessionId, "fs", path] as const,

  fsContent: (serverId: string, sessionId: string, path: string) =>
    [serverId, "sessions", sessionId, "fs-content", path] as const,
};

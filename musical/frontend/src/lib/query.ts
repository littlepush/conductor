// TanStack Query 装配与 queryKey 约定（方案 §4.4）：
// - queryKey 统一以 serverId 开头（[serverId, 'sessions'] 等），天然隔离多服务器缓存；
// - zustand 只放客户端状态，服务端数据一律进 Query，不复制进 store（防两份真相）。

import { QueryClient } from "@tanstack/react-query";

/** 全局 QueryClient：在 app/providers.tsx 挂到 React 树。 */
export const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      // 服务器离线 / 重启是常态（本地个人部署），失败快速透出由界面处理
      retry: 1,
      staleTime: 5_000,
    },
  },
});

/** queryKey 约定：第一维永远是 serverId。 */
export const queryKeys = {
  /** 健康检查（探活，S3.1 / S3.6） */
  health: (serverId: string) => [serverId, "health"] as const,
  /** 带延迟测量的探活（S3 外壳批量探活；挂在 health 键的下一级，
   * 使按 health 前缀的失效同时刷新本键，又不与 health 的原始
   * HealthInfo 数据形态撞缓存——两种形态同一个键会互相污染） */
  healthProbe: (serverId: string) => [serverId, "health", "probe"] as const,
  /** 会话列表（S2 侧栏，按服务器分组刷新） */
  sessions: (serverId: string) => [serverId, "sessions"] as const,
  /** 会话详情 */
  session: (serverId: string, sessionId: string) => [serverId, "sessions", sessionId] as const,
  /** turn 列表 */
  turns: (serverId: string, sessionId: string) => [serverId, "sessions", sessionId, "turns"] as const,
  /** turn 详情（右栏 TURN 面板） */
  turn: (serverId: string, sessionId: string, turnId: string) =>
    [serverId, "sessions", sessionId, "turns", turnId] as const,
  /** provider metadata（S2 输入区四下拉、S3.4） */
  metadata: (serverId: string, workdir: string | undefined) =>
    [serverId, "metadata", workdir ?? ""] as const,
  /** provider 清单（轻量缓存汇总） */
  providers: (serverId: string) => [serverId, "providers"] as const,
  /** 模板列表（S3.2） */
  templates: (serverId: string) => [serverId, "templates"] as const,
  /** 模板详情（S3.3 画布） */
  template: (serverId: string, name: string) => [serverId, "templates", name] as const,
  /** 模板画布形态（api.md §11.5；挂在模板键下一级，模板删除后的失效同时清理） */
  templateCanvas: (serverId: string, name: string) => [serverId, "templates", name, "canvas"] as const,
  /** 新建会话的上次选择记忆（api.md §4.7；创建成功后失效重读） */
  lastSelected: (serverId: string) => [serverId, "last-selected"] as const,
  /** 用量统计（S3.7；daily_days 参与键，7d/30d 切换即换缓存） */
  stats: (serverId: string, dailyDays: 7 | 30) => [serverId, "stats", dailyDays] as const,
  /** Webroot settings (S3.9 Debug; GET / PUT /api/settings/webroot) */
  webroot: (serverId: string) => [serverId, "settings", "webroot"] as const,
  /** 列目录（文件查看抽屉；path 参与键） */
  fsList: (serverId: string, sessionId: string, path: string) =>
    [serverId, "sessions", sessionId, "fs", path] as const,
  /** 读文件内容 */
  fsContent: (serverId: string, sessionId: string, path: string) =>
    [serverId, "sessions", sessionId, "fs-content", path] as const,
};

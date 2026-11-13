// 会话列表实时同步接线（api.md §7 服务器作用域通知帧 + §4.6 清单，2026-11-08）：
// 多端（mac + iPad 等多个浏览器连同一台 podium）场景下，任一端新建 / 删除
// 会话、登记 / 移除已打开清单、手动改名，其他端的侧栏要秒级跟上——服务端在
// 这四类操作写库成功后广播服务器作用域通知帧，本模块是前端的统一接收端：
// - 对每台可建连的服务器订阅 /ws/client 的 scope:"server"（BASIC 服务器
//   subscribeServerEvents 内部不建连——列表同步维持 15 秒轮询现状）；
// - sessions_changed(created) → 节流失效该服务器的会话列表查询（重拉补上
//   新条目）；deleted → 立即从清单镜像移除（dropLocal，防残留条目被点击）
//   + 同样失效重拉；
// - opened_sessions_changed → 按服务器刷新清单镜像（refreshOpenedSessionsFor，
//   只重建该服务器的条目）；registered 的条目还需要会话元数据，一并失效列表；
// - custom_skins_changed → 按服务器重拉自定义皮肤清单（refreshCustomSkinsFor，
//   api.md §4.8；运行时注入与选中核对在 stores/customSkins 联动）；
// - 断线恢复（onReconnected）→ 一次失效 + 清单刷新补齐断线期间的遗漏
//   （通知帧不补发，重拉幂等，api.md §7）。
//
// 装在应用启动级（main.tsx，与 installServerRemovalSync 同一位置）：侧栏在
// 任何页面都存在，列表通知是全局关切，不挂在某个页面组件里。服务器清单
// 变化时跟随：新增服务器补订阅，被删服务器退订并清理节流定时器。

import { queryClient, queryKeys } from "../lib/query";
import { subscribeServerEvents } from "../lib/ws/client";
import type { ServerListFrame } from "../lib/ws/frames";
import { refreshCustomSkinsFor } from "../stores/customSkins";
import { refreshOpenedSessionsFor, useOpenedSessionsStore } from "../stores/openedSessions";
import { useServersStore } from "../stores/servers";
import type { ServerEntry } from "../lib/api/types";

/** 帧失效的节流间隔：同一波多个帧合并到一次重拉（与 SessionConsolePage 同口径）。 */
const INVALIDATE_THROTTLE_MS = 2_000;

/** 应用启动时调用一次：订阅全部服务器的列表变更通知并跟随服务器清单变化。 */
export function installServerEventSync(): () => void {
  /** serverId → 退订函数（服务器被删时调用并清理） */
  const unsubscribes = new Map<string, () => void>();
  /** serverId → 节流定时器句柄（失效合并；null = 无在途定时器） */
  const throttleTimers = new Map<string, number | null>();

  const invalidateSessionsSoon = (serverId: string): void => {
    if (throttleTimers.get(serverId) !== undefined && throttleTimers.get(serverId) !== null) {
      return;
    }
    throttleTimers.set(
      serverId,
      window.setTimeout(() => {
        throttleTimers.set(serverId, null);
        void queryClient.invalidateQueries({ queryKey: queryKeys.sessions(serverId) });
      }, INVALIDATE_THROTTLE_MS),
    );
  };

  const clearThrottle = (serverId: string): void => {
    const timer = throttleTimers.get(serverId);
    if (timer !== undefined && timer !== null) {
      window.clearTimeout(timer);
    }
    throttleTimers.delete(serverId);
  };

  /** metadata 查询的节流失效（providers_changed；前缀匹配覆盖全部 workdir 变体）。 */
  const invalidateMetadataSoon = (serverId: string): void => {
    const key = `metadata:${serverId}`;
    if (throttleTimers.get(key) !== undefined && throttleTimers.get(key) !== null) {
      return;
    }
    throttleTimers.set(
      key,
      window.setTimeout(() => {
        throttleTimers.set(key, null);
        // queryKeys.metadata = [serverId, "metadata", workdir]；前缀匹配让
        // 全部 workdir 变体一起重拉（provider 探测与 workdir 无关，Issue #47）
        void queryClient.invalidateQueries({ queryKey: [serverId, "metadata"] });
      }, INVALIDATE_THROTTLE_MS),
    );
  };

  const handleEvent = (serverId: string, frame: ServerListFrame): void => {
    if (frame.frame === "sessions_changed") {
      if (frame.action === "deleted") {
        // 先就地移除清单条目（立即反馈，防点击已删会话），列表随后重拉对齐
        useOpenedSessionsStore.getState().dropLocal(serverId, frame.session_id);
      }
      invalidateSessionsSoon(serverId);
      return;
    }
    if (frame.frame === "custom_skins_changed") {
      // custom_skins_changed：按服务器重拉自定义皮肤清单（api.md §4.8；
      // 选中核对与运行时变量注入在 stores/customSkins 里联动）
      void refreshCustomSkinsFor(serverId);
      return;
    }
    if (frame.frame === "providers_changed") {
      // providers_changed：provider 可用性变化（Issue #178，podium 后台定期
      // 探测）——失效 metadata 查询，provider / model 下拉自动重拉更新；
      // 翻转的 provider 由 podium 调度器单点重采，重采完成的补齐走
      // metadata_updated 帧（Issue #184）
      invalidateMetadataSoon(serverId);
      return;
    }
    if (frame.frame === "metadata_updated") {
      // metadata_updated：单个 provider 能力清单重采完成（Issue #184，podium
      // 后台逐 provider 采集落库即发）——失效 metadata 查询，重拉必然拼装
      // 命中（毫秒级），下拉与 ProvidersPage 逐 provider 更新
      invalidateMetadataSoon(serverId);
      return;
    }
    // opened_sessions_changed：登记 / 移除都按服务器刷新清单镜像；
    // registered 的条目侧栏渲染还需要会话元数据（元数据来自 sessions 查询）
    void refreshOpenedSessionsFor(serverId);
    if (frame.action === "registered") {
      invalidateSessionsSoon(serverId);
    }
  };

  const subscribeServer = (server: ServerEntry): void => {
    if (unsubscribes.has(server.id)) {
      return;
    }
    const serverId = server.id;
    unsubscribes.set(
      serverId,
      subscribeServerEvents(
        server,
        (frame) => handleEvent(serverId, frame),
      () => {
        // 断线恢复（首连不触发）：一次失效补齐断线期间错过的全部变化
        invalidateSessionsSoon(serverId);
        invalidateMetadataSoon(serverId);
        void refreshOpenedSessionsFor(serverId);
        void refreshCustomSkinsFor(serverId);
      },
      ),
    );
  };

  const syncWithServersStore = (): void => {
    const servers = useServersStore.getState().servers;
    const aliveIds = new Set(servers.map((server) => server.id));
    for (const server of servers) {
      subscribeServer(server);
    }
    for (const [serverId, unsubscribe] of [...unsubscribes]) {
      if (!aliveIds.has(serverId)) {
        unsubscribe();
        unsubscribes.delete(serverId);
        clearThrottle(serverId);
        clearThrottle(`metadata:${serverId}`);
      }
    }
  };

  syncWithServersStore();
  const unsubscribeStore = useServersStore.subscribe(syncWithServersStore);
  return () => {
    unsubscribeStore();
    for (const [serverId, unsubscribe] of [...unsubscribes]) {
      unsubscribe();
      clearThrottle(serverId);
      clearThrottle(`metadata:${serverId}`);
    }
    unsubscribes.clear();
  };
}

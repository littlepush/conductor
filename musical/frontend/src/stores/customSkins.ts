// 自定义皮肤库镜像（api.md §4.8，musical Issue #123）：皮肤本体存每台
// podium 的 custom_skins 表，本 store 按服务器分组缓存清单——和模板、服务商
// 清单同一归属（外观页 / 编辑器消费当前激活服务器的清单）。
//
// 同步模型：启动 refreshCustomSkins() 对每台服务器全量拉取；WS 服务器作用域
// 帧 custom_skins_changed（api.md §7）驱动 refreshCustomSkinsFor 单服务器重拉；
// 本窗口的创建 / 更新 / 删除先调 API，成功后以响应就地更新清单（本窗口不发
// 帧，重拉由其他窗口的帧驱动语义在此等价幂等）。
//
// 运行时注入与选中回退：清单每次变化后 ① rebuildCustomSkinStyles 用全体
// 服务器的皮肤重建 CSS 变量注入（规则多了无害，省掉跨服务器去重）；②
// reconcileCustomSkinSelection 校验当前选中——选中值是自定义 id 但不在激活
// 服务器清单里（被别的窗口删除、皮肤属于另一台服务器）时回退 terminal 并
// 清缓存（design-spec.md §四的失效回退规则），绝不出现半套配色。

import { create } from "zustand";

import {
  createCustomSkin as apiCreate,
  listCustomSkins,
  removeCustomSkin as apiRemove,
  updateCustomSkin as apiUpdate,
  type CustomSkin,
  type CustomSkinPayload,
} from "../lib/api/customSkins";
import { rebuildCustomSkinStyles } from "../lib/customSkinRuntime";
import { selectActiveServer, useServersStore } from "./servers";
import { isCustomSkinId, useUiStore } from "./ui";

interface CustomSkinsState {
  /** 服务器 id -> 该 podium 的皮肤清单（created_at 升序，服务端排序）。 */
  byServer: Record<string, CustomSkin[]>;
  /** 创建（编辑器新建）：成功后以响应就地更新清单。 */
  create: (serverId: string, payload: CustomSkinPayload) => Promise<CustomSkin>;
  /** 更新（编辑器编辑）：成功后以响应就地更新清单。 */
  update: (serverId: string, skinId: string, payload: Partial<CustomSkinPayload>) => Promise<CustomSkin>;
  /** 删除（编辑器危险操作）：成功后就地移除并核对选中。 */
  remove: (serverId: string, skinId: string) => Promise<void>;
}

export const useCustomSkinsStore = create<CustomSkinsState>((_set, get) => ({
  byServer: {},

  create: async (serverId, payload) => {
    const server = findServer(serverId);
    if (!server) throw new Error(`Server not found: ${serverId}`);
    const skin = await apiCreate(server, payload);
    applyServerList(serverId, [...(get().byServer[serverId] ?? []), skin]);
    return skin;
  },

  update: async (serverId, skinId, payload) => {
    const server = findServer(serverId);
    if (!server) throw new Error(`Server not found: ${serverId}`);
    const skin = await apiUpdate(server, skinId, payload);
    const list = (get().byServer[serverId] ?? []).map((item) => (item.id === skinId ? skin : item));
    applyServerList(serverId, list);
    return skin;
  },

  remove: async (serverId, skinId) => {
    const server = findServer(serverId);
    if (!server) throw new Error(`Server not found: ${serverId}`);
    await apiRemove(server, skinId);
    applyServerList(serverId, (get().byServer[serverId] ?? []).filter((item) => item.id !== skinId));
  },
}));

function findServer(serverId: string) {
  return useServersStore.getState().servers.find((server) => server.id === serverId) ?? null;
}

/** 写回一台服务器的清单并联动：整体重建变量注入 + 核对选中。 */
function applyServerList(serverId: string, list: CustomSkin[]): void {
  const byServer = { ...useCustomSkinsStore.getState().byServer, [serverId]: list };
  useCustomSkinsStore.setState({ byServer });
  afterListsChanged();
}

/** 清单变化后的联动：重建注入 + 核对选中（全 store 共用一条路径）。 */
function afterListsChanged(): void {
  const { byServer } = useCustomSkinsStore.getState();
  rebuildCustomSkinStyles(Object.values(byServer).flat());
  reconcileCustomSkinSelection();
}

/** 选中核对（每次清单变化后调用）：
 * 1. 选中值是自定义 id 且在激活服务器清单里——若 data-skin 尚未应用（启动时
 *    缓存未命中、先按 terminal 渲染的场景），补一次应用（一次性切换）；
 * 2. 不在清单里（被别的窗口删除、皮肤属于另一台服务器）→ 回退 terminal + 清缓存。 */
export function reconcileCustomSkinSelection(): void {
  const { skin, setCustomSkin, fallbackToDefaultSkin } = useUiStore.getState();
  if (!isCustomSkinId(skin)) return;
  const active = selectActiveServer(useServersStore.getState());
  const list = active ? (useCustomSkinsStore.getState().byServer[active.id] ?? []) : [];
  const found = list.find((item) => item.id === skin);
  if (found) {
    if (document.documentElement.dataset.skin !== skin) {
      setCustomSkin(found);
    }
    return;
  }
  fallbackToDefaultSkin();
}

/** 启动调用：对每台服务器全量拉取一次（与 refreshOpenedSessions 同节奏；失败的服务器保持空，下次帧驱动重拉）。 */
export async function refreshCustomSkins(): Promise<void> {
  const servers = useServersStore.getState().servers;
  await Promise.allSettled(servers.map((server) => refreshCustomSkinsFor(server.id)));
}

/** 按服务器拉取皮肤清单（WS 帧驱动 / 启动共用）：拉取失败保持现状，下一次成功拉取再对齐。 */
export async function refreshCustomSkinsFor(serverId: string): Promise<void> {
  const server = findServer(serverId);
  if (!server) {
    applyServerList(serverId, []);
    return;
  }
  try {
    const data = await listCustomSkins(server);
    // 以服务端排序为准整体重建（幂等，乱序安全）
    applyServerList(serverId, data.items);
  } catch {
    // 拉取失败（离线等）：保持现状
  }
}

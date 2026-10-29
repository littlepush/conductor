// S2 会话页实例注册表（会话页多实例正式方案 §4.3）：
// 内容区按 服务器/会话 多实例常驻挂载，切换会话只是显隐。本表只回答两件事——
// 「哪些实例挂载着、最近使用顺序如何」与「关闭某个实例后该激活谁」；
// 「哪个实例可见」永远由当前路由解析得出（路由订阅是激活的唯一入口，
// 见 app/sessionRouteSync.ts）。
//
// 生命周期规则（唯一口径，方案 §4.3 规则表）：
// - 打开（侧栏 / S1 弹窗 / S3.1 / 发送新建 / URL 直达）：路由订阅同步 touch，
//   挂载并移到表尾；
// - 切换：touch 已挂载实例移到表尾，其余不动（隐藏实例保持挂载、订阅与数据）；
// - 离线打开：离线服务器的会话照常 touch 挂载、呈现既有离线态；恢复在线后
//   由实例组件的订阅副作用自动重订阅补拉（与服务器闪断同一行规则）；
// - × 关闭 / 服务器删除：走 closeInstance（关闭动作层：清草稿、抽屉归属清理、
//   决定下一激活目标），evict 只是其中「卸载」这一步；
// - LRU 淘汰（超出 MAX_SESSION_INSTANCES）：touch 时卸载表首，草稿保留
//   （用户输入优先保护），淘汰只做 evict + 抽屉归属清理，不清草稿；
// - 服务器闪断：实例保持挂载、时间线数据保留，订阅由组件层退订，
//   恢复在线后自动重订阅；
// - 进入设置中心 / 刷新：控制台外壳卸载，全部实例随之卸载（组件卸载层清理）。
//
// 清理分两层（方案 §4.3）：组件卸载层（WS 退订 + resetSession，挂在实例组件
// 卸载副作用里，无差别执行）；关闭动作层（仅 × 关闭与服务器删除执行，
// 见 features/console/closeInstance.ts）。

import { create } from "zustand";

/** 一个挂载中的会话页实例标识。 */
export interface SessionInstanceRef {
  serverId: string;
  sessionId: string;
}

/** 实例数上限：再开新会话时卸载最久没看的实例（当前会话刚被 touch 到表尾，不会被卸）。 */
export const MAX_SESSION_INSTANCES = 8;

interface SessionInstancesState {
  /** 挂载中的实例（LRU 顺序：首 = 最久没看，尾 = 刚看） */
  instances: SessionInstanceRef[];
  /**
   * 路由指向某会话时调用：没在表里就挂载，在就移到最新（表尾）。
   * 超出上限淘汰表首，返回被淘汰的实例（无淘汰返回 null），供调用方做
   * LRU 淘汰的抽屉归属清理——淘汰保留草稿，不经过 closeInstance。
   */
  touch: (ref: SessionInstanceRef) => SessionInstanceRef | null;
  /** 卸载指定实例（× 关闭 / 服务器删除 / LRU 淘汰共用的出表动作） */
  evict: (ref: SessionInstanceRef) => void;
  /**
   * 关闭 excluding 之后应激活的实例：表中排除它之后的最末位
   * （最近使用的剩余实例）；表空返回 null（回空白草稿页）。
   */
  nextActivate: (excluding: SessionInstanceRef) => SessionInstanceRef | null;
}

function instanceKey(ref: SessionInstanceRef): string {
  return `${ref.serverId}/${ref.sessionId}`;
}

export const useSessionInstancesStore = create<SessionInstancesState>((set, get) => ({
  instances: [],

  touch: (ref) => {
    const key = instanceKey(ref);
    const rest = get().instances.filter((item) => instanceKey(item) !== key);
    const next = [...rest, ref];
    let evicted: SessionInstanceRef | null = null;
    while (next.length > MAX_SESSION_INSTANCES) {
      evicted = next.shift() ?? null;
    }
    set({ instances: next });
    return evicted;
  },

  evict: (ref) => {
    const key = instanceKey(ref);
    set({ instances: get().instances.filter((item) => instanceKey(item) !== key) });
  },

  nextActivate: (excluding) => {
    const key = instanceKey(excluding);
    const rest = get().instances.filter((item) => instanceKey(item) !== key);
    return rest[rest.length - 1] ?? null;
  },
}));

// S2 会话页实例表（Issue #24 多实例改造）：
// 内容区按 服务器/会话 多实例常驻挂载，切换会话只是显隐，每实例保留各自的
// 滚动位置、展开 turn、选中态、输入区内联状态。本表只记「哪些实例挂在页面上」，
// 按最近使用排序（首 = 最久没看），超出上限就卸载最久没看的实例——实例从页面
// 消失时，它自己的 cleanup（关 WS 通道 + resetSession 清时间线数据）跟着执行，
// 这里不做数据清理。侧栏 × 关闭页签 = 立刻卸载该实例（evict）。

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
  /** 路由指向某会话时调用：没在表里就挂载，在就移到最新（表尾） */
  touch: (ref: SessionInstanceRef) => void;
  /** 侧栏 × 关闭页签：立即卸载该实例 */
  evict: (ref: SessionInstanceRef) => void;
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
    while (next.length > MAX_SESSION_INSTANCES) {
      next.shift();
    }
    set({ instances: next });
  },

  evict: (ref) => {
    const key = instanceKey(ref);
    set({ instances: get().instances.filter((item) => instanceKey(item) !== key) });
  },
}));

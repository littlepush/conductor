// 终端会话注册表（会话页多实例正式方案 §4.7）：终端面板按服务器保活——
// 面板开着时跟随当前服务器显示对应服务器的终端；切到另一台服务器的会话时，
// 旧终端保持挂载隐藏（PTY 连接不断、回滚内容保留），新服务器的终端不存在则
// 新建。同时活着的终端最多 MAX_TERMINAL_SESSIONS（3）个，超出挂断最久未使用的。
//
// 面板开合是内存态（不持久化，刷新默认收起）——每次连接都是全新的终端进程，
// 记住「开着」只会开出空终端；terminalOpen 持久化键位随本 store 落地从
// conductor.panels 废弃（旧数据读取忽略，见 lib/storage/panels.ts）。
//
// 挂断语义沿用定稿：收起面板 = 全部挂断（清空保活表，终端体组件卸载时关 WS，
// 服务端随之回收 PTY 子进程）；服务器删除 = 挂断该服务器的终端
// （closeServerInstances 调用 hangupServer，方案阶段 3 WBS）。
//
// 本 store 只回答「哪些服务器的终端体该挂着、最近使用顺序如何」；
// 真正的挂断动作是终端体组件的卸载副作用（唯一清理入口原则，方案 §4.1）。

import { create } from "zustand";

/** 同时活着的终端数上限：再 ensure 一台服务器时挂断最久未使用的。 */
export const MAX_TERMINAL_SESSIONS = 3;

interface TerminalSessionsState {
  /** 面板开合（内存态，不持久化；默认收起） */
  open: boolean;
  /** 活着的终端的 serverId 列表（LRU 顺序：首 = 最久未用，尾 = 刚看） */
  sessions: string[];
  /** 开合面板；收起（false）= 先全部挂断（清空保活表）再收 */
  setOpen: (open: boolean) => void;
  /**
   * 显示某服务器的终端：已在表内只移到表尾（纯显隐，PTY 不断）；没有则
   * 新建（追加表尾）。超出上限挂断表首（最久未用），返回被淘汰的 serverId
   * （无淘汰返回 null）——终端体随列表变化卸载，挂断发生在卸载副作用里。
   */
  ensure: (serverId: string) => string | null;
  /** 挂断某台服务器的终端（服务器删除联动；不在表中为 no-op） */
  hangupServer: (serverId: string) => void;
  /** 全部挂断（收起面板的语义本体） */
  hangupAll: () => void;
}

export const useTerminalSessionsStore = create<TerminalSessionsState>((set, get) => ({
  open: false,
  sessions: [],

  setOpen: (open) => {
    // 收起 = 全部挂断：清空保活表，终端体组件卸载时关 WS（定稿语义）
    set(open ? { open } : { open, sessions: [] });
  },

  ensure: (serverId) => {
    const rest = get().sessions.filter((id) => id !== serverId);
    const next = [...rest, serverId];
    let evicted: string | null = null;
    while (next.length > MAX_TERMINAL_SESSIONS) {
      evicted = next.shift() ?? null;
    }
    set({ sessions: next });
    return evicted;
  },

  hangupServer: (serverId) => {
    set({ sessions: get().sessions.filter((id) => id !== serverId) });
  },

  hangupAll: () => {
    set({ sessions: [] });
  },
}));

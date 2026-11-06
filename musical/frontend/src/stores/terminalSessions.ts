// 终端会话注册表（会话页多实例正式方案 §4.7 + 2026-11-06 多终端实例）：
// 终端面板按「实例」保活——同一台服务器可同时开多个终端（页签 "local #N"，
// 类比 VSCode）；切到另一台服务器的会话时，旧服务器的终端保持挂载隐藏
// （PTY 连接不断、回滚内容保留），回来时接着用。同时活着的终端实例最多
// MAX_TERMINAL_SESSIONS 个（跨服务器合计），超出挂断最久未使用的。
//
// 每个实例 = 一条 WS 连接 = 服务端一个 PTY 子进程（api.md §16：客户端
// 重连即新终端，实例没有「重连」，只有挂断旧实例、新建实例）。
//
// 面板开合是内存态（不持久化，刷新默认收起）——每次连接都是全新的终端进程，
// 记住「开着」只会开出空终端；terminalOpen 持久化键位随本 store 落地从
// conductor.panels 废弃（旧数据读取忽略，见 lib/storage/panels.ts）。
//
// 挂断语义沿用定稿：收起面板 = 全部挂断（清空保活表，终端体组件卸载时关 WS，
// 服务端随之回收 PTY 子进程）；服务器删除 = 挂断该服务器的全部终端实例
// （closeServerInstances 调用 hangupServer，方案阶段 3 WBS）；页签 × = 挂断
// 单个实例。挂断的唯一动作是终端体组件卸载（唯一清理入口原则，方案 §4.1）。
//
// 本 store 只回答「哪些终端实例该挂着、当前显示哪个、最近使用顺序如何」；
// 真正的挂断动作是终端体组件的卸载副作用。

import { create } from "zustand";

/** 同时活着的终端实例总数上限（跨服务器合计）：超出挂断最久未使用的。
 *  多实例后按实例计数（原按服务器计 3 台），放宽到 8 个实例。 */
export const MAX_TERMINAL_SESSIONS = 8;

/** 一个活着的终端实例。 */
export interface TerminalInstanceRef {
  /** 实例 id（`${serverId}#${index}`，服务器内编号单调递增不复用，React key 用） */
  id: string;
  serverId: string;
  /** 服务器内编号：页签文案 "local #N" 的 N。挂断不回收编号——
   *  新建的页签不复用刚挂断的号码，避免与回滚里的旧输出混淆。 */
  index: number;
}

interface TerminalSessionsState {
  /** 面板开合（内存态，不持久化；默认收起） */
  open: boolean;
  /** 活着的终端实例（LRU 顺序：首 = 最久未用，尾 = 刚看 / 刚建） */
  sessions: TerminalInstanceRef[];
  /** 当前显示的实例 id（面板头页签选中态、终端区可见 pane） */
  activeId: string | null;
  /** 各服务器的下一个编号起点（已用最大值；单调递增，挂断不回收） */
  counters: Record<string, number>;
  /** 开合面板；收起（false）= 先全部挂断（清空保活表与激活项）再收 */
  setOpen: (open: boolean) => void;
  /**
   * 保底某服务器有可见终端（面板开着时当前服务器必走这里）：已有实例 →
   * 激活最近的一个并移到表尾（纯显隐，PTY 不断）；没有 → 新建一个。
   * 新建超出上限时挂断表首（最久未用），返回被淘汰实例（无淘汰返回
   * null）——终端体随列表变化卸载，挂断发生在卸载副作用里。
   */
  ensure: (serverId: string) => TerminalInstanceRef | null;
  /** 「+」新终端：为指定服务器追加一个实例并激活（编号 +1），返回被淘汰实例 */
  create: (serverId: string) => TerminalInstanceRef | null;
  /** 点页签：激活该实例并移到表尾（LRU 保护：刚看过的不会被淘汰） */
  activate: (id: string) => void;
  /**
   * 页签 × 挂断单个实例：关的不是激活实例只移除；关的是激活实例则激活
   * 同服务器最近的剩余实例；同服务器已没有剩余 → 原地新建一个（面板开着
   * 当前服务器必有终端的不变量，等同旧「+」按钮的重启语义；要全部挂断
   * 用面板右上 ×）。
   */
  close: (id: string) => void;
  /** 挂断某台服务器的全部终端实例（服务器删除联动；不在表中为 no-op） */
  hangupServer: (serverId: string) => void;
  /** 全部挂断（收起面板的语义本体） */
  hangupAll: () => void;
}

export const useTerminalSessionsStore = create<TerminalSessionsState>((set, get) => {
  /** 新建实例入表尾（含 LRU 淘汰 + 编号推进），返回新实例与被淘汰实例。 */
  function spawn(serverId: string): { created: TerminalInstanceRef; evicted: TerminalInstanceRef | null } {
    const { sessions, counters } = get();
    const index = (counters[serverId] ?? 0) + 1;
    const created: TerminalInstanceRef = { id: `${serverId}#${index}`, serverId, index };
    const next = [...sessions, created];
    let evicted: TerminalInstanceRef | null = null;
    while (next.length > MAX_TERMINAL_SESSIONS) {
      evicted = next.shift() ?? null;
    }
    set({ sessions: next, counters: { ...counters, [serverId]: index } });
    return { created, evicted };
  }

  /** 把已在表内的实例移到表尾并激活（no-op 时不发通知，避免无谓重渲染）。 */
  function touch(target: TerminalInstanceRef): void {
    const { sessions, activeId } = get();
    if (activeId === target.id && sessions[sessions.length - 1]?.id === target.id) {
      return;
    }
    set({
      sessions: [...sessions.filter((inst) => inst.id !== target.id), target],
      activeId: target.id,
    });
  }

  return {
    open: false,
    sessions: [],
    activeId: null,
    counters: {},

    setOpen: (open) => {
      // 收起 = 全部挂断：清空保活表，终端体组件卸载时关 WS（定稿语义）
      set(open ? { open } : { open, sessions: [], activeId: null });
    },

    ensure: (serverId) => {
      const existing = [...get().sessions].reverse().find((inst) => inst.serverId === serverId);
      if (existing) {
        touch(existing);
        return null;
      }
      const { created, evicted } = spawn(serverId);
      set({ activeId: created.id });
      return evicted;
    },

    create: (serverId) => {
      const { created, evicted } = spawn(serverId);
      set({ activeId: created.id });
      return evicted;
    },

    activate: (id) => {
      const target = get().sessions.find((inst) => inst.id === id);
      if (target) {
        touch(target);
      }
    },

    close: (id) => {
      const { sessions, activeId } = get();
      const target = sessions.find((inst) => inst.id === id);
      if (!target) {
        return;
      }
      const rest = sessions.filter((inst) => inst.id !== id);
      if (id !== activeId) {
        set({ sessions: rest });
        return;
      }
      const sibling = [...rest].reverse().find((inst) => inst.serverId === target.serverId);
      if (sibling) {
        // 激活同服务器最近剩余实例，并移到表尾（不激活到表尾的话它可能
        // 停在表首，下一次新建淘汰就把「当前显示中」的实例挂断了）
        set({ sessions: [...rest.filter((inst) => inst.id !== sibling.id), sibling], activeId: sibling.id });
        return;
      }
      // 同服务器没有剩余实例：原地新建（重启语义，保证面板开着时当前服务器
      // 必有终端）
      set({ sessions: rest });
      const { created } = spawn(target.serverId);
      set({ activeId: created.id });
    },

    hangupServer: (serverId) => {
      const { sessions, activeId } = get();
      const rest = sessions.filter((inst) => inst.serverId !== serverId);
      if (rest.length === sessions.length) {
        return;
      }
      // 激活实例在其中 → 回落到表尾（最近使用的剩余实例），由 TerminalDock
      // 的 ensure 按新的当前服务器兜底修正
      const activeGone = activeId !== null && !rest.some((inst) => inst.id === activeId);
      set({
        sessions: rest,
        ...(activeGone ? { activeId: rest[rest.length - 1]?.id ?? null } : {}),
      });
    },

    hangupAll: () => {
      set({ sessions: [], activeId: null });
    },
  };
});

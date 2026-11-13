// S2.4 输入草稿（方案 §4.4）：空白页签与会话页签的输入内容（文本、附件、
// 四下拉取值）在内存里的暂存。设计约定草稿不写入浏览器本地存储（§3.3-③ 键位
// 表没有草稿键），刷新即清空；会话建立后草稿清空（S2 输入区，U5 接线）。
// 五选择框（template / provider / agent / thought / model）在空白页签另有
// 服务端记忆恢复来源（api.md §4.7，lib/api/lastSelected.ts：回填上次创建会话
// 选用的值），草稿本身仍不写入浏览器本地存储。

import { create } from "zustand";

/** 单个页签的草稿内容。 */
export interface Draft {
  text: string;
  /** 已上传附件（uri 是构造 resource_link 块的数据源，api.md §15） */
  attachments: { name: string; uri: string; size: number }[];
  provider: string | null;
  agent: string | null;
  thoughtLevel: string | null;
  /** 模型（metadata models 条目 id；null = 不指定，Issue #21）——按页签键（blank 或 sessionId）记录 */
  model: string | null;
  /** 编排模板名（null = none 单一模式，api.md §4.1 conductor_template） */
  template: string | null;
  autoChooseEnabled?: boolean;
  workdir: string;
  /** 更新时刻（毫秒时间戳），页签列表排序用 */
  updatedAt: number;
}

/** 空白页签（S2.4）的固定草稿键。 */
export const DRAFT_KEY_BLANK = "blank";

function emptyDraft(): Draft {
  return {
    text: "",
    attachments: [],
    provider: null,
    agent: null,
    thoughtLevel: null,
    model: null,
    template: null,
    autoChooseEnabled: false,
    workdir: "",
    updatedAt: Date.now(),
  };
}

/**
 * 空草稿常量：selector 场景（useDraftStore((s) => s.drafts[key]) ?? EMPTY_DRAFT）用，
 * 避免在 selector 里调用 getDraft() 返回新对象引用导致 zustand 无限重渲染。
 * updatedAt 为模块加载时刻——空草稿不渲染时间标签，无影响。
 */
export const EMPTY_DRAFT: Draft = emptyDraft();

interface DraftState {
  /** 按页签键存放（blank 或 sessionId） */
  drafts: Record<string, Draft>;
  /** 取草稿（不存在返回空草稿，不落库） */
  getDraft: (key: string) => Draft;
  /** 局部更新草稿（updatedAt 自动刷新） */
  updateDraft: (key: string, patch: Partial<Omit<Draft, "updatedAt">>) => void;
  /** 清空某个页签的草稿（发送成功后调用） */
  clearDraft: (key: string) => void;
}

export const useDraftStore = create<DraftState>((set, get) => ({
  drafts: {},

  getDraft: (key) => get().drafts[key] ?? emptyDraft(),

  updateDraft: (key, patch) => {
    const current = get().drafts[key] ?? emptyDraft();
    set({ drafts: { ...get().drafts, [key]: { ...current, ...patch, updatedAt: Date.now() } } });
  },

  clearDraft: (key) => {
    const drafts = { ...get().drafts };
    delete drafts[key];
    set({ drafts });
  },
}));

// S1 打开会话弹窗的开关状态（方案 §6.1）。
// 挂在 zustand 而不是组件里，因为：
// - S2 侧栏 NEW SESSION（U5）与 S3 的入口都能开同一个弹窗；
// - fixture 态可以在渲染前直接把弹窗置为打开（复用 servers store 的 seed 模式）。
// 页签内容与表单值是组件内状态（关掉再开重置），这里只放「开不开、哪个页签」。

import { create } from "zustand";

export type OpenSessionTab = "blank" | "history";

interface OpenSessionState {
  open: boolean;
  tab: OpenSessionTab;
  openModal: (tab?: OpenSessionTab) => void;
  closeModal: () => void;
  setTab: (tab: OpenSessionTab) => void;
}

export const useOpenSessionStore = create<OpenSessionState>((set) => ({
  open: false,
  tab: "blank",
  openModal: (tab) => set({ open: true, ...(tab ? { tab } : {}) }),
  closeModal: () => set({ open: false }),
  setTab: (tab) => set({ tab }),
}));

// 全局复制轻提示（设计稿 S2.2 注记规格，navigation.md「其他」表）：
// 右下角浮层（距右 / 下边各 20），底色 bg-elevated + 描边 border-strong，
// 圆角 radius-ctl，✓ accent + 文字 12px；节奏 150ms 淡入上移 4px → 停 1600ms →
// 150ms 淡出；颜色全取 CSS 变量，三套皮肤自动联动。
// Copy session_id / workdir chip / 文件查看复制按钮等一切复制操作共用 showToast()。

import { create } from "zustand";

export interface ToastItem {
  id: number;
  /** 提示文字（如 "copied"） */
  text: string;
  /** 动画阶段：enter = 淡入中，in = 停留，leave = 淡出中 */
  phase: "enter" | "in" | "leave";
  /** 固定提示（fixture 像素对比用）：不参与自动消退 */
  pinned: boolean;
}

interface ToastState {
  items: ToastItem[];
  push: (item: ToastItem) => void;
  patch: (id: number, phase: ToastItem["phase"]) => void;
  remove: (id: number) => void;
}

let nextId = 1;

export const useToastStore = create<ToastState>((set) => ({
  items: [],
  push: (item) => set((s) => ({ items: [...s.items.slice(-2), item] })),
  patch: (id, phase) =>
    set((s) => ({ items: s.items.map((t) => (t.id === id ? { ...t, phase } : t)) })),
  remove: (id) => set((s) => ({ items: s.items.filter((t) => t.id !== id) })),
}));

const ENTER_MS = 150;
const HOLD_MS = 1600;
const LEAVE_MS = 150;

/**
 * 弹一条复制轻提示（全局唯一入口）。同频触发最多叠 3 条，
 * 每条按 150ms 淡入 → 1600ms 停留 → 150ms 淡出自动消退。
 */
export function showToast(text = "copied"): void {
  const id = nextId++;
  useToastStore.getState().push({ id, text, phase: "enter", pinned: false });
  window.setTimeout(() => useToastStore.getState().patch(id, "in"), ENTER_MS);
  window.setTimeout(() => useToastStore.getState().patch(id, "leave"), ENTER_MS + HOLD_MS);
  window.setTimeout(() => useToastStore.getState().remove(id), ENTER_MS + HOLD_MS + LEAVE_MS);
}







import { create } from "zustand";

export interface ToastItem {
  id: number;

  text: string;

  phase: "enter" | "in" | "leave";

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





export function showToast(text = "copied"): void {
  const id = nextId++;
  useToastStore.getState().push({ id, text, phase: "enter", pinned: false });
  window.setTimeout(() => useToastStore.getState().patch(id, "in"), ENTER_MS);
  window.setTimeout(() => useToastStore.getState().patch(id, "leave"), ENTER_MS + HOLD_MS);
  window.setTimeout(() => useToastStore.getState().remove(id), ENTER_MS + HOLD_MS + LEAVE_MS);
}

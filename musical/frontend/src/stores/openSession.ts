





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

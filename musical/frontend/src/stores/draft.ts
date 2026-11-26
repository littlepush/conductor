






import { create } from "zustand";


export interface Draft {
  text: string;

  attachments: { name: string; uri: string; size: number }[];
  provider: string | null;
  agent: string | null;
  thoughtLevel: string | null;

  model: string | null;

  template: string | null;
  autoChooseEnabled?: boolean;
  workdir: string;

  updatedAt: number;
}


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






export const EMPTY_DRAFT: Draft = emptyDraft();

interface DraftState {

  drafts: Record<string, Draft>;

  getDraft: (key: string) => Draft;

  updateDraft: (key: string, patch: Partial<Omit<Draft, "updatedAt">>) => void;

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
